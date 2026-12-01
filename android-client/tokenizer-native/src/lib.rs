use jni::objects::{JClass,JObjectArray,JString};
use jni::sys::jlongArray;
use jni::JNIEnv;
use std::panic::{catch_unwind,AssertUnwindSafe};
use std::sync::{Mutex,OnceLock};
use tokenizers::{Tokenizer,PaddingParams,PaddingStrategy,TruncationParams};

static TOKENIZER: OnceLock<Mutex<Option<(String,Tokenizer)>>> = OnceLock::new();

fn encode(env:&mut JNIEnv, path:JString, texts:JObjectArray)->Result<jlongArray,Box<dyn std::error::Error>>{
    let path:String=env.get_string(&path)?.into();
    let n=env.get_array_length(&texts)?;
    if !(1..=16).contains(&n){return Err("batch_size".into());}
    let mut data=Vec::new();
    for i in 0..n{
        let text=JString::from(env.get_object_array_element(&texts,i)?);
        let value:String=env.get_string(&text)?.into();
        env.delete_local_ref(text)?;
        if value.len()>262144{return Err("text_size".into());}
        data.push(value);
    }
    let mut cached=TOKENIZER.get_or_init(||Mutex::new(None)).lock().map_err(|_|"tokenizer_lock")?;
    if cached.as_ref().map(|x|x.0.as_str())!=Some(path.as_str()){
        let mut tok=Tokenizer::from_file(&path).map_err(|_|"tokenizer_load")?;
        tok.with_truncation(Some(TruncationParams{max_length:512,..Default::default()})).map_err(|_|"truncation")?;
        let pad=tok.token_to_id("<pad>").unwrap_or(1);
        tok.with_padding(Some(PaddingParams{strategy:PaddingStrategy::BatchLongest,pad_id:pad,pad_token:"<pad>".into(),..Default::default()}));
        *cached=Some((path,tok));
    }
    let enc=cached.as_ref().ok_or("tokenizer_missing")?.1.encode_batch(data,true).map_err(|_|"tokenizer_encode")?;
    let width=enc.first().ok_or("empty_encoding")?.len();
    if width==0||width>512||enc.iter().any(|e|e.len()!=width){return Err("encoding_shape".into());}
    let mut result=Vec::<i64>::with_capacity(2+2*n as usize*width);
    result.extend([n as i64,width as i64]);
    for e in &enc{result.extend(e.get_ids().iter().map(|&x|x as i64));}
    for e in &enc{result.extend(e.get_attention_mask().iter().map(|&x|x as i64));}
    let arr=env.new_long_array(result.len() as i32)?;
    env.set_long_array_region(&arr,0,&result)?;
    Ok(arr.into_raw())
}

#[no_mangle]
pub extern "system" fn Java_org_nprgm_client_SemanticEncoder_encodeTokens(mut env:JNIEnv,_class:JClass,path:JString,texts:JObjectArray)->jlongArray{
    match catch_unwind(AssertUnwindSafe(||encode(&mut env,path,texts))){
        Ok(Ok(arr))=>arr,
        _=>{
            if !env.exception_check().unwrap_or(true){let _=env.throw_new("java/lang/IllegalStateException","semantic_tokenizer_failed");}
            std::ptr::null_mut()
        }
    }
}
