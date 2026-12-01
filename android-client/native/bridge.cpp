#include <jni.h>
#include "llama.h"
#include <sys/stat.h>
#include <unistd.h>
#include <vector>
#include <algorithm>
#include <string>
#include <memory>
#include <mutex>
#include <cstring>
#include <stdexcept>
#include <atomic>
#include <cstdio>
static std::mutex guard;
static void silent_log(enum ggml_log_level,const char*,void*){}
static void fail(JNIEnv* env,const char* msg){jclass e=env->FindClass("java/io/IOException");if(e)env->ThrowNew(e,msg);}
static std::atomic<bool> cancelled{false};
static std::unique_ptr<llama_model, decltype(&llama_model_free)> cached(nullptr, llama_model_free);
static struct stat cached_file{};
static off_t cached_offset = 0;
static std::unique_ptr<llama_context, decltype(&llama_free)> warm_context(nullptr, llama_free);
static int warm_window = 0;
static std::vector<llama_token> prompt_prefix;
static std::vector<uint8_t> prefix_state;

static void reset_context() {
 warm_context.reset();
 warm_window = 0;
 prompt_prefix.clear();
 prefix_state = {};
 prefix_state.shrink_to_fit();
}

static void prefill(llama_context * ctx, const std::vector<llama_token> & tokens, int from, int to, bool structured) {
 for (int offset=from; offset<to; offset+=512) {
  if (structured && cancelled.load()) throw std::runtime_error("cancelled");
  int count=std::min(512,to-offset);
  if (llama_decode(ctx,llama_batch_get_one(const_cast<llama_token *>(tokens.data()+offset),count))!=0)
   throw std::runtime_error(structured && cancelled.load()?"cancelled":"prompt_decode_failed");
 }
}

static void prepare_prompt(llama_context * ctx, std::vector<llama_token> & tokens,
                           const std::string & prefix, const llama_vocab * vocab, bool structured) {
 auto memory=llama_get_memory(ctx);
 if (memory) llama_memory_clear(memory,false);
 int prefix_count=0;
 if (structured && memory && !prefix.empty()) {
  std::vector<llama_token> candidate(prefix.size());
  int count=llama_tokenize(vocab,prefix.data(),prefix.size(),candidate.data(),candidate.size(),false,true);
  if (count>=128 && count<static_cast<int>(tokens.size()) &&
      std::equal(candidate.begin(),candidate.begin()+count,tokens.begin())) {
   candidate.resize(count);
   if (!prefix_state.empty() && prompt_prefix==candidate &&
       llama_state_seq_set_data(ctx,prefix_state.data(),prefix_state.size(),0)==prefix_state.size()) {
    prefix_count=count;
   } else if (prompt_prefix!=candidate || !prefix_state.empty()) {
    llama_memory_clear(memory,false);
    prefill(ctx,tokens,0,count,structured);
    prompt_prefix=std::move(candidate);
    size_t bytes=llama_state_seq_get_size(ctx,0);
    prefix_state.clear();
    if (bytes>0 && bytes<=64*1024*1024) {
     prefix_state.resize(bytes);
     if (llama_state_seq_get_data(ctx,prefix_state.data(),bytes,0)!=bytes) prefix_state.clear();
    }
    prefix_count=count;
   }
  }
 }
 prefill(ctx,tokens,prefix_count,tokens.size(),structured);
}

static constexpr const char * JSON_RULES = R"gbnf(
object ::= "{" ws (string ws ":" ws value (ws "," ws string ws ":" ws value)*)? ws "}"
array ::= "[" ws (value (ws "," ws value)*)? ws "]"
value ::= object | array | string | number | "true" | "false" | "null"
string ::= "\"" string-char* "\""
string-char ::= [^"\\\x00-\x1F] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F]{4})
number ::= "-"? ("0" | [1-9] [0-9]*) ("." [0-9]+)? ([eE] [-+]? [0-9]+)?
ws ::= [ \t\r\n]*
)gbnf";

static const std::string JSON_GRAMMAR = std::string("root ::= ws object ws\n") + JSON_RULES;
static const std::string PORTABLE_RULES = std::string(R"gbnf(
proposal ::= "{" ws "\"draft\"" sep "\"" scene-start string-char* "\"" (ws "," ws detail)* ws "}"
opening ::= "{" ws "\"draft\"" sep opening-text ws "}"
opening-text ::= "\"" scene-start string-char{1,700} [.!?…] "\""
scene-start ::= [^"\\\x00-\x20{[]
request ::= "{" ws "\"requests\"" sep "[" ws object (ws "," ws object)* ws "]" ws "}"
detail ::= ("\"seconds\"" sep unsigned | "\"location\"" sep string | "\"present\"" sep names
          | "\"beat\"" sep beat | "\"events\"" sep events | "\"memory\"" sep array | "\"focus\"" sep string)
events ::= "[" ws (event (ws "," ws event)*)? ws "]"
event ::= ("{" ws "\"seconds\"" sep unsigned ws "," ws "\"summary\"" sep string
         ws "," ws "\"visibility\"" sep visibility ws "," ws "\"operations\"" sep array
         (ws "," ws event-detail)* ws "}")
event-detail ::= ("\"based_on\"" sep array | "\"witnesses\"" sep names | "\"knowledge_routes\"" sep array)
visibility ::= "\"gm_only\"" | "\"player_known\""
sep ::= ws ":" ws
unsigned ::= "0" | [1-9] [0-9]*
names ::= "[" ws (string (ws "," ws string)*)? ws "]"
beat ::= ("\"routine\"" | "\"character\"" | "\"discovery\"" | "\"decision\"" | "\"conflict\""
        | "\"consequence\"" | "\"transition\"" | "\"combat\"")
)gbnf") + JSON_RULES;
static const std::string PORTABLE_GRAMMAR = std::string("root ::= ws (proposal | request) ws\n") + PORTABLE_RULES;
static const std::string OPENING_GRAMMAR = std::string("root ::= ws opening ws\n") + PORTABLE_RULES;

static jbyteArray generate(JNIEnv* env, jint fd, jlong start, jlong length, jbyteArray system, jbyteArray user,
                           jint limit, jint window, jint threads, jint batch_threads, jfloat temperature, bool structured, int format) {
 std::lock_guard<std::mutex> lock(guard);
 try{
  if(structured && cancelled.load())throw std::runtime_error("cancelled");
  if(!system||!user||limit<1||limit>2048||(window!=2048&&window!=4096&&window!=8192&&window!=16384&&window!=32768&&window!=65536)||threads<2||threads>8||temperature<0||temperature>1.5f)throw std::runtime_error("invalid_request");
  struct stat st{};if(fstat(fd,&st)!=0||!S_ISREG(st.st_mode)||st.st_size<1024)throw std::runtime_error("model_not_seekable");
  if(start<0 || start>st.st_size || (start && (length<1024 || length>st.st_size-start || start%32!=0)) ||
      batch_threads<2 || batch_threads>8) throw std::runtime_error("model_slice");
  auto read=[&](jbyteArray arr){
   jsize n=env->GetArrayLength(arr);if(n<1||n>131072)throw std::runtime_error("prompt_size");
   std::string s(n,'\0');env->GetByteArrayRegion(arr,0,n,reinterpret_cast<jbyte*>(&s[0]));
   if(env->ExceptionCheck()||s.find('\0')!=std::string::npos)throw std::runtime_error("prompt_encoding");return s;
  };
  auto sys=read(system),usr=read(user);
  llama_log_set(silent_log,nullptr);
  static bool init=false;if(!init){llama_backend_init();init=true;}
  auto mp=llama_model_default_params();mp.n_gpu_layers=0;
  if (!cached || cached_offset!=start || st.st_dev!=cached_file.st_dev || st.st_ino!=cached_file.st_ino ||
       st.st_size!=cached_file.st_size || st.st_mtim.tv_sec!=cached_file.st_mtim.tv_sec ||
       st.st_mtim.tv_nsec!=cached_file.st_mtim.tv_nsec) {
    reset_context();
    cached.reset();
    std::string path="/proc/self/fd/"+std::to_string(fd);
    if (start) {
     std::unique_ptr<FILE, decltype(&fclose)> file(fopen(path.c_str(),"rb"),fclose);
     if (!file || fseeko(file.get(),start,SEEK_SET)!=0) throw std::runtime_error("model_slice");
     cached.reset(llama_model_load_from_file_ptr(file.get(),mp));
    } else {
     cached.reset(llama_model_load_from_file(path.c_str(),mp));
    }
    cached_file = st;
    cached_offset = start;
  }
  llama_model * model=cached.get();
  if(!model)throw std::runtime_error("model_load_failed");
  if(!llama_model_has_decoder(model)||llama_model_has_encoder(model))throw std::runtime_error("unsupported_model");
  char arch[64]={};llama_model_meta_val_str(model,"general.architecture",arch,sizeof(arch));
  bool qwen=std::strcmp(arch,"qwen35")==0;
  std::string prompt, prefix;
  if(qwen){
   prefix="<|im_start|>system\n"+sys+"<|im_end|>\n<|im_start|>user\n";
   prompt=prefix+usr+"<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n";
  }else{
   const char* tmpl=llama_model_chat_template(model,nullptr);
   if(!tmpl)throw std::runtime_error("chat_template_missing");
   llama_chat_message msgs[]={{"system",sys.c_str()},{"user",usr.c_str()}};
   int count=llama_chat_apply_template(tmpl,msgs,2,true,nullptr,0);
   if(count<=0||count>262144)throw std::runtime_error("unsupported_chat_template");
   std::vector<char> buf(count+1);
   int actual=llama_chat_apply_template(tmpl,msgs,2,true,buf.data(),buf.size());
   if(actual!=count)throw std::runtime_error("chat_template_error");
   prompt.assign(buf.data(),actual);
  }
  int size=prompt.size();
  auto vocab=llama_model_get_vocab(model);
  int n=llama_tokenize(vocab,prompt.data(),size,nullptr,0,false,true);
  if(n>=0||n < -window)throw std::runtime_error("tokenize_failed");
  std::vector<llama_token> ids(-n);
  n=llama_tokenize(vocab,prompt.data(),size,ids.data(),ids.size(),false,true);
  if(n<=0||n+limit>window)throw std::runtime_error("context_budget");
  ids.resize(n);
  if (!warm_context || window!=warm_window) {
   reset_context();
   auto cp=llama_context_default_params();cp.n_ctx=window;cp.n_batch=512;cp.n_ubatch=256;
   cp.n_threads=threads;cp.n_threads_batch=batch_threads;
   warm_context.reset(llama_init_from_model(model,cp));
   warm_window=window;
  }
  auto ctx=warm_context.get();
  if(!ctx)throw std::runtime_error("context_create_failed");
  llama_set_n_threads(ctx,threads,batch_threads);
  if (structured) llama_set_abort_callback(ctx, [](void*) { return cancelled.load(); }, nullptr);
  else llama_set_abort_callback(ctx,nullptr,nullptr);
  prepare_prompt(ctx,ids,prefix,vocab,structured);
  std::unique_ptr<llama_sampler,decltype(&llama_sampler_free)> sampler(llama_sampler_chain_init(llama_sampler_chain_default_params()),llama_sampler_free);
  if(sampler){
   if (structured) {
    const auto & rules = format==2 ? OPENING_GRAMMAR : format==1 ? PORTABLE_GRAMMAR : JSON_GRAMMAR;
    auto grammar = llama_sampler_init_grammar(vocab, rules.c_str(), "root");
    if (!grammar) throw std::runtime_error("grammar_failed");
    llama_sampler_chain_add(sampler.get(), grammar);
   }
   if(temperature>0)llama_sampler_chain_add(sampler.get(),llama_sampler_init_top_k(40));
   if (format && qwen) llama_sampler_chain_add(sampler.get(),llama_sampler_init_penalties(llama_vocab_n_tokens(vocab),192,1.05f,0.0f,1.2f));
   if(temperature==0)llama_sampler_chain_add(sampler.get(),llama_sampler_init_greedy());
   else{llama_sampler_chain_add(sampler.get(),llama_sampler_init_top_p(0.9f,1));llama_sampler_chain_add(sampler.get(),llama_sampler_init_temp(temperature));llama_sampler_chain_add(sampler.get(),llama_sampler_init_dist(LLAMA_DEFAULT_SEED));}
  }
  if(!sampler)throw std::runtime_error("sampler_failed");
  std::string output;
  bool inside=false, escaped=false, seen=false, complete=false;
  int depth=0;
  for(int i=0;i<limit;i++){
   if(structured && cancelled.load())throw std::runtime_error("cancelled");
   llama_token tok=llama_sampler_sample(sampler.get(),ctx,-1);
   if(llama_vocab_is_eog(vocab,tok))break;
   char piece[256];int bytes=llama_token_to_piece(vocab,tok,piece,sizeof(piece),0,false);
   if(bytes<0)throw std::runtime_error("piece_too_large");
   output.append(piece,bytes);
   if (structured) {
    for (int j=0; j<bytes; ++j) {
     const char c=piece[j];
     if (inside) {
      if (escaped) escaped=false;
      else if(c=='\\') escaped=true;
      else if(c=='"') inside=false;
     } else if(c=='"') inside=true;
     else if(c=='{' || c=='[') { ++depth; seen=true; }
     else if(c=='}' || c==']') --depth;
    }
    if (seen && depth==0 && !inside) { complete=true; break; }
   }
   if(i+1<limit&&llama_decode(ctx,llama_batch_get_one(&tok,1))!=0)throw std::runtime_error(structured && cancelled.load()?"cancelled":"generation_failed");
  }
  if(structured && !complete)throw std::runtime_error("incomplete_output");
  if(output.empty())throw std::runtime_error("empty_generation");
  jbyteArray result=env->NewByteArray(output.size());
  if(result)env->SetByteArrayRegion(result,0,output.size(),reinterpret_cast<const jbyte*>(output.data()));
  return result;
 }catch(const std::exception& e){fail(env,e.what());return nullptr;}catch(...){fail(env,"native_generation_failed");return nullptr;}
}

extern "C" JNIEXPORT jbyteArray JNICALL Java_org_nprgm_client_LocalQwen_generateChat(
 JNIEnv* env,jclass,jint fd,jlong start,jlong length,jbyteArray system,jbyteArray user,jint limit,jint window,jint threads,jint batch_threads,jfloat temperature) {
 return generate(env,fd,start,length,system,user,limit,window,threads,batch_threads,temperature,false,0);
}
extern "C" JNIEXPORT jbyteArray JNICALL Java_org_nprgm_client_LocalQwen_generateStructured(
 JNIEnv* env,jclass,jint fd,jlong start,jlong length,jbyteArray system,jbyteArray user,jint limit,jint window,jint threads,jint batch_threads,jfloat temperature,jint format) {
 return generate(env,fd,start,length,system,user,limit,window,threads,batch_threads,temperature,true,format);
}
extern "C" JNIEXPORT void JNICALL Java_org_nprgm_client_LocalQwen_resetCancellation(JNIEnv*,jclass) { cancelled.store(false); }
extern "C" JNIEXPORT void JNICALL Java_org_nprgm_client_LocalQwen_cancel(JNIEnv*,jclass) { cancelled.store(true); }
extern "C" JNIEXPORT void JNICALL Java_org_nprgm_client_LocalQwen_release(JNIEnv*,jclass) {
 std::lock_guard<std::mutex> lock(guard);
 reset_context();
 cached.reset();
}
