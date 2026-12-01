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
static std::mutex guard;
static void silent_log(enum ggml_log_level,const char*,void*){}
static void fail(JNIEnv* env,const char* msg){jclass e=env->FindClass("java/io/IOException");if(e)env->ThrowNew(e,msg);}
static std::atomic<bool> cancelled{false};
static std::unique_ptr<llama_model, decltype(&llama_model_free)> cached(nullptr, llama_model_free);
static struct stat cached_file{};

static constexpr const char * JSON_GRAMMAR = R"gbnf(
root ::= ws object ws
object ::= "{" ws (string ws ":" ws value (ws "," ws string ws ":" ws value)*)? ws "}"
array ::= "[" ws (value (ws "," ws value)*)? ws "]"
value ::= object | array | string | number | "true" | "false" | "null"
string ::= "\"" ([^"\\\x00-\x1F] | "\\" (["\\/bfnrt] | "u" [0-9a-fA-F]{4}))* "\""
number ::= "-"? ("0" | [1-9] [0-9]*) ("." [0-9]+)? ([eE] [-+]? [0-9]+)?
ws ::= [ \t\r\n]*
)gbnf";

static jbyteArray generate(JNIEnv* env, jint fd, jbyteArray system, jbyteArray user,
                           jint limit, jint window, jint threads, jfloat temperature, bool structured) {
 std::lock_guard<std::mutex> lock(guard);
 try{
  if(structured && cancelled.load())throw std::runtime_error("cancelled");
  if(!system||!user||limit<1||limit>2048||(window!=2048&&window!=4096&&window!=8192&&window!=16384&&window!=32768&&window!=65536)||threads<2||threads>8||temperature<0||temperature>1.5f)throw std::runtime_error("invalid_request");
  struct stat st{};if(fstat(fd,&st)!=0||!S_ISREG(st.st_mode)||st.st_size<1024)throw std::runtime_error("model_not_seekable");
  auto read=[&](jbyteArray arr){
   jsize n=env->GetArrayLength(arr);if(n<1||n>131072)throw std::runtime_error("prompt_size");
   std::string s(n,'\0');env->GetByteArrayRegion(arr,0,n,reinterpret_cast<jbyte*>(&s[0]));
   if(env->ExceptionCheck()||s.find('\0')!=std::string::npos)throw std::runtime_error("prompt_encoding");return s;
  };
  auto sys=read(system),usr=read(user);
  llama_log_set(silent_log,nullptr);
  static bool init=false;if(!init){llama_backend_init();init=true;}
  auto mp=llama_model_default_params();mp.n_gpu_layers=0;
  std::string path="/proc/self/fd/"+std::to_string(fd);
  std::unique_ptr<llama_model, decltype(&llama_model_free)> ephemeral(nullptr, llama_model_free);
  llama_model * model;
  if (structured) {
   if (!cached || st.st_dev!=cached_file.st_dev || st.st_ino!=cached_file.st_ino ||
       st.st_size!=cached_file.st_size || st.st_mtim.tv_sec!=cached_file.st_mtim.tv_sec ||
       st.st_mtim.tv_nsec!=cached_file.st_mtim.tv_nsec) {
    cached.reset();
    cached.reset(llama_model_load_from_file(path.c_str(), mp));
    cached_file = st;
   }
   model = cached.get();
  } else {
   ephemeral.reset(llama_model_load_from_file(path.c_str(), mp));
   model = ephemeral.get();
  }
  if(!model)throw std::runtime_error("model_load_failed");
  if(!llama_model_has_decoder(model)||llama_model_has_encoder(model))throw std::runtime_error("unsupported_model");
  char arch[64]={};llama_model_meta_val_str(model,"general.architecture",arch,sizeof(arch));
  std::string prompt;
  if(std::string(arch)=="qwen35"){
   prompt="<|im_start|>system\n"+sys+"<|im_end|>\n<|im_start|>user\n"+usr+"<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n";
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
  auto cp=llama_context_default_params();cp.n_ctx=window;cp.n_batch=512;cp.n_ubatch=256;cp.n_threads=threads;cp.n_threads_batch=threads;
  std::unique_ptr<llama_context,decltype(&llama_free)> ctx(llama_init_from_model(model,cp),llama_free);
  if(!ctx)throw std::runtime_error("context_create_failed");
  if (structured) llama_set_abort_callback(ctx.get(), [](void*) { return cancelled.load(); }, nullptr);
  for(int off=0;off<n;off+=512){
   if(structured && cancelled.load())throw std::runtime_error("cancelled");
   int chunk=std::min(512,n-off);
   if(llama_decode(ctx.get(),llama_batch_get_one(ids.data()+off,chunk))!=0)throw std::runtime_error(structured && cancelled.load()?"cancelled":"prompt_decode_failed");
  }
  std::unique_ptr<llama_sampler,decltype(&llama_sampler_free)> sampler(llama_sampler_chain_init(llama_sampler_chain_default_params()),llama_sampler_free);
  if(sampler){
   if (structured) {
    auto grammar = llama_sampler_init_grammar(vocab, JSON_GRAMMAR, "root");
    if (!grammar) throw std::runtime_error("grammar_failed");
    llama_sampler_chain_add(sampler.get(), grammar);
   }
   if(temperature==0)llama_sampler_chain_add(sampler.get(),llama_sampler_init_greedy());
   else{llama_sampler_chain_add(sampler.get(),llama_sampler_init_top_k(40));llama_sampler_chain_add(sampler.get(),llama_sampler_init_top_p(0.9f,1));llama_sampler_chain_add(sampler.get(),llama_sampler_init_temp(temperature));llama_sampler_chain_add(sampler.get(),llama_sampler_init_dist(LLAMA_DEFAULT_SEED));}
  }
  if(!sampler)throw std::runtime_error("sampler_failed");
  std::string output;
  bool inside=false, escaped=false, seen=false, complete=false;
  int depth=0;
  for(int i=0;i<limit;i++){
   if(structured && cancelled.load())throw std::runtime_error("cancelled");
   llama_token tok=llama_sampler_sample(sampler.get(),ctx.get(),-1);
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
   if(i+1<limit&&llama_decode(ctx.get(),llama_batch_get_one(&tok,1))!=0)throw std::runtime_error(structured && cancelled.load()?"cancelled":"generation_failed");
  }
  if(structured && !complete)throw std::runtime_error("incomplete_output");
  if(output.empty())throw std::runtime_error("empty_generation");
  jbyteArray result=env->NewByteArray(output.size());
  if(result)env->SetByteArrayRegion(result,0,output.size(),reinterpret_cast<const jbyte*>(output.data()));
  return result;
 }catch(const std::exception& e){fail(env,e.what());return nullptr;}catch(...){fail(env,"native_generation_failed");return nullptr;}
}

extern "C" JNIEXPORT jbyteArray JNICALL Java_org_nprgm_client_LocalQwen_generateChat(
 JNIEnv* env,jclass,jint fd,jbyteArray system,jbyteArray user,jint limit,jint window,jint threads,jfloat temperature) {
 return generate(env,fd,system,user,limit,window,threads,temperature,false);
}
extern "C" JNIEXPORT jbyteArray JNICALL Java_org_nprgm_client_LocalQwen_generateStructured(
 JNIEnv* env,jclass,jint fd,jbyteArray system,jbyteArray user,jint limit,jint window,jint threads,jfloat temperature) {
 return generate(env,fd,system,user,limit,window,threads,temperature,true);
}
extern "C" JNIEXPORT void JNICALL Java_org_nprgm_client_LocalQwen_resetCancellation(JNIEnv*,jclass) { cancelled.store(false); }
extern "C" JNIEXPORT void JNICALL Java_org_nprgm_client_LocalQwen_cancel(JNIEnv*,jclass) { cancelled.store(true); }
extern "C" JNIEXPORT void JNICALL Java_org_nprgm_client_LocalQwen_release(JNIEnv*,jclass) {
 std::lock_guard<std::mutex> lock(guard);
 cached.reset();
}
