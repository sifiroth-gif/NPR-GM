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
static std::mutex guard;
static void silent_log(enum ggml_log_level,const char*,void*){}
static void fail(JNIEnv* env,const char* msg){jclass e=env->FindClass("java/io/IOException");if(e)env->ThrowNew(e,msg);}
extern "C" JNIEXPORT jbyteArray JNICALL Java_org_nprgm_client_LocalQwen_generate(
 JNIEnv* env,jclass,jint fd,jbyteArray rendered,jint limit){
 std::lock_guard<std::mutex> lock(guard);
 try{
  if(!rendered||limit<1||limit>384)throw std::runtime_error("invalid_request");
  struct stat st{};if(fstat(fd,&st)!=0||!S_ISREG(st.st_mode)||st.st_size<1024)throw std::runtime_error("model_not_seekable");
  jsize size=env->GetArrayLength(rendered);if(size<1||size>32768)throw std::runtime_error("prompt_size");
  std::string prompt(size,'\0');env->GetByteArrayRegion(rendered,0,size,reinterpret_cast<jbyte*>(&prompt[0]));
  if(env->ExceptionCheck())return nullptr;
  llama_log_set(silent_log,nullptr);
  static bool init=false;if(!init){llama_backend_init();init=true;}
  auto mp=llama_model_default_params();mp.n_gpu_layers=0;
  std::string path="/proc/self/fd/"+std::to_string(fd);
  std::unique_ptr<llama_model,decltype(&llama_model_free)> model(llama_model_load_from_file(path.c_str(),mp),llama_model_free);
  if(!model)throw std::runtime_error("model_load_failed");
  char arch[64]={};if(llama_model_meta_val_str(model.get(),"general.architecture",arch,sizeof(arch))<0||std::string(arch)!="qwen35")
    throw std::runtime_error("not_qwen35_dense");
  auto vocab=llama_model_get_vocab(model.get());
  int n=llama_tokenize(vocab,prompt.data(),size,nullptr,0,false,true);
  if(n>=0||n < -2048)throw std::runtime_error("tokenize_failed");
  std::vector<llama_token> ids(-n);
  n=llama_tokenize(vocab,prompt.data(),size,ids.data(),ids.size(),false,true);
  if(n<=0||n+limit>2048)throw std::runtime_error("context_budget");
  ids.resize(n);
  auto cp=llama_context_default_params();cp.n_ctx=2048;cp.n_batch=512;cp.n_ubatch=256;cp.n_threads=4;cp.n_threads_batch=4;
  std::unique_ptr<llama_context,decltype(&llama_free)> ctx(llama_init_from_model(model.get(),cp),llama_free);
  if(!ctx)throw std::runtime_error("context_create_failed");
  for(int off=0;off<n;off+=512){
   int chunk=std::min(512,n-off);
   if(llama_decode(ctx.get(),llama_batch_get_one(ids.data()+off,chunk))!=0)throw std::runtime_error("prompt_decode_failed");
  }
  std::unique_ptr<llama_sampler,decltype(&llama_sampler_free)> sampler(llama_sampler_init_greedy(),llama_sampler_free);
  if(!sampler)throw std::runtime_error("sampler_failed");
  std::string output;
  for(int i=0;i<limit;i++){
   llama_token tok=llama_sampler_sample(sampler.get(),ctx.get(),-1);
   if(llama_vocab_is_eog(vocab,tok))break;
   char piece[256];int bytes=llama_token_to_piece(vocab,tok,piece,sizeof(piece),0,false);
   if(bytes<0)throw std::runtime_error("piece_too_large");
   output.append(piece,bytes);
   if(i+1<limit&&llama_decode(ctx.get(),llama_batch_get_one(&tok,1))!=0)throw std::runtime_error("generation_failed");
  }
  if(output.empty())throw std::runtime_error("empty_generation");
  jbyteArray result=env->NewByteArray(output.size());
  if(result)env->SetByteArrayRegion(result,0,output.size(),reinterpret_cast<const jbyte*>(output.data()));
  return result;
 }catch(const std::exception& e){fail(env,e.what());return nullptr;}catch(...){fail(env,"native_generation_failed");return nullptr;}
}
