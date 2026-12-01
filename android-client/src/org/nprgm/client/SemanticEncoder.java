package org.nprgm.client;

import ai.onnxruntime.*;
import java.io.File;
import java.nio.LongBuffer;
import java.util.*;

/** Same E5 ONNX graph and Hugging Face tokenizer as the original NPR encoder.
 * Attention-mask mean pooling followed by L2 normalization. No network here. */
public final class SemanticEncoder {
    private static native long[] encodeTokens(String tokenizer,String[] text);
    private static OrtSession session;
    private static String loadedPath="";

    private static final class Runtime {
        static { System.loadLibrary("npr_tokenizer"); }
        static final OrtEnvironment ENV=OrtEnvironment.getEnvironment();
    }

    private static void open(String directory)throws Exception{
        File model=new File(directory,"model.onnx").getCanonicalFile();
        if(!model.isFile()||model.length()==0)throw new IllegalStateException("semantic_model_missing");
        String path=model.getPath();
        if(session!=null&&loadedPath.equals(path))return;
        if(session!=null){session.close();session=null;loadedPath="";}
        try(OrtSession.SessionOptions options=new OrtSession.SessionOptions()){
            options.setIntraOpNumThreads(2);
            options.setInterOpNumThreads(1);
            session=Runtime.ENV.createSession(path,options);
        }
        loadedPath=path;
        if(!session.getInputNames().contains("input_ids")||!session.getInputNames().contains("attention_mask")){
            session.close();session=null;loadedPath="";throw new IllegalStateException("semantic_input_shape");
        }
    }
    public static synchronized float[][] encode(String directory,String[] texts,int maxTokens)throws Exception{
        if(maxTokens<2||maxTokens>512)throw new IllegalArgumentException("semantic_max_tokens");
        if(texts==null||texts.length<1||texts.length>96)throw new IllegalArgumentException("semantic_batch");
        open(directory);
        File tokenizer=new File(directory,"tokenizer.json");
        if(!tokenizer.isFile())throw new IllegalStateException("semantic_tokenizer_missing");
        float[][] vectors=new float[texts.length][384];
        // Smaller batches limit mobile memory; same mask/pooling/normalization.
        for(int start=0;start<texts.length;start+=4){
            String[] part=Arrays.copyOfRange(texts,start,Math.min(start+4,texts.length));
            long[] encoded=encodeTokens(tokenizer.getCanonicalPath(),part);
            if(encoded==null||encoded.length<2)throw new IllegalStateException("semantic_tokens");
            int batch=(int)encoded[0],width=(int)encoded[1],count=batch*width;
            if(batch!=part.length||width<1||width>512||encoded.length!=2+2*count)throw new IllegalStateException("semantic_shape");
            long[] ids=Arrays.copyOfRange(encoded,2,2+count),mask=Arrays.copyOfRange(encoded,2+count,2+2*count);
            if (width > maxTokens) {
                long[] shortIds = new long[batch * maxTokens];
                long[] shortMask = new long[shortIds.length];
                for (int row = 0; row < batch; row++) {
                    int offset = row * width;
                    int cut = row * maxTokens;
                    System.arraycopy(ids, offset, shortIds, cut, maxTokens);
                    System.arraycopy(mask, offset, shortMask, cut, maxTokens);
                    int last = width - 1;
                    while (last > 0 && mask[offset + last] == 0) last--;
                    if (last >= maxTokens) shortIds[cut + maxTokens - 1] = ids[offset + last];
                }
                ids = shortIds;
                mask = shortMask;
                width = maxTokens;
                count = batch * width;
            }
            long[] shape={batch,width};
            try(OnnxTensor tokens=OnnxTensor.createTensor(Runtime.ENV,LongBuffer.wrap(ids),shape);
                OnnxTensor attention=OnnxTensor.createTensor(Runtime.ENV,LongBuffer.wrap(mask),shape);
                OnnxTensor types=OnnxTensor.createTensor(Runtime.ENV,LongBuffer.wrap(new long[count]),shape)){
                Map<String,OnnxTensor> feed=new HashMap<>();
                feed.put("input_ids",tokens);feed.put("attention_mask",attention);
                if(session.getInputNames().contains("token_type_ids"))feed.put("token_type_ids",types);
                try(OrtSession.Result result=session.run(feed)){
                    Object output=result.get(0).getValue();
                    if(!(output instanceof float[][][]))throw new IllegalStateException("semantic_output_type");
                    float[][][] hidden=(float[][][])output;
                    if(hidden.length!=batch)throw new IllegalStateException("semantic_output_batch");
                    for(int i=0;i<batch;i++){
                        if(hidden[i].length!=width)throw new IllegalStateException("semantic_output_width");
                        float[] vector=vectors[start+i];int observed=0;
                        for(int k=0;k<width;k++){
                            if(hidden[i][k].length!=384)throw new IllegalStateException("semantic_output_dim");
                            if(mask[i*width+k]==0)continue;
                            observed++;
                            for(int d=0;d<384;d++)vector[d]+=hidden[i][k][d];
                        }
                        if(observed==0)throw new IllegalStateException("semantic_mask");
                        double norm=0;
                        for(int d=0;d<384;d++){vector[d]/=observed;norm+=(double)vector[d]*vector[d];}
                        norm=Math.sqrt(norm);
                        if(!Double.isFinite(norm)||norm<1e-12)throw new IllegalStateException("semantic_norm");
                        for(int d=0;d<384;d++)vector[d]/=(float)norm;
                    }
                }
            }
        }
        return vectors;
    }
    public static synchronized void release()throws Exception{
        if(session!=null)session.close();
        session=null;loadedPath="";
    }
}
