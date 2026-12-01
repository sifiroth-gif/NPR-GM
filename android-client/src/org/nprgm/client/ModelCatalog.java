package org.nprgm.client;

import java.io.*;
import java.net.*;
import java.security.MessageDigest;
import java.util.Locale;
import java.util.function.BooleanSupplier;
import java.util.function.LongConsumer;

/** Public pinned weights only. No campaign data or authentication is transmitted. */
final class ModelCatalog {
    static final class Entry {
        final String id,label,url,sha;
        final long size;
        Entry(String id,String label,String url,String sha,long size){
            this.id=id;this.label=label;this.url=url;this.sha=sha;this.size=size;
        }
    }
    static final Entry[] ENTRIES={
        new Entry("qwen35-2b","Qwen3.5-2B · Q4_K_M · 1,28 ГБ",
            "https://huggingface.co/unsloth/Qwen3.5-2B-GGUF/resolve/f6d5376be1edb4d416d56da11e5397a961aca8ae/Qwen3.5-2B-Q4_K_M.gguf",
            "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223",1280835840L),
        new Entry("qwen35-4b","Qwen3.5-4B · Q4_K_M · 3,03 ГБ",
            "https://huggingface.co/ggml-org/Qwen3.5-4B-GGUF/resolve/8d43d974efc48399cb58957ad49c8b26bf5a109c/Qwen3.5-4B-Q4_K_M.gguf",
            "217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14",3032091584L),
        new Entry("qwen35-9b","Qwen3.5-9B · Q4_K_M · 5,68 ГБ",
            "https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/resolve/dcb5858fb5302827076259ceafff1690cb56d736/Qwen3.5-9B-Q4_K_M.gguf",
            "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8",5680522464L)
    };
    static File installed(File root,Entry e){return new File(root,e.id+".gguf");}
    static File partial(File root,Entry e){return new File(root,e.id+".part");}
    static boolean allowed(URL u){
        String h=u.getHost().toLowerCase(Locale.ROOT);
        return "https".equals(u.getProtocol())&&u.getUserInfo()==null&&(u.getPort()==-1||u.getPort()==443)
          &&(h.equals("huggingface.co")||h.endsWith(".huggingface.co")||h.endsWith(".hf.co")||h.equals("github.com")||h.equals("release-assets.githubusercontent.com")||h.equals("objects.githubusercontent.com"));
    }
    static boolean validRange(String header,long offset,long size){
        return ("bytes "+offset+"-"+(size-1)+"/"+size).equals(header);
    }
    private static void check(BooleanSupplier pause)throws InterruptedIOException{
        if(pause.getAsBoolean())throw new InterruptedIOException("paused");
    }
    private static HttpURLConnection connect(Entry e,long offset,BooleanSupplier pause)throws Exception{
        URL u=new URL(e.url);
        for(int i=0;i<8;i++){
            check(pause);if(!allowed(u))throw new IOException("redirect_origin");
            HttpURLConnection c=(HttpURLConnection)u.openConnection();
            c.setInstanceFollowRedirects(false);c.setConnectTimeout(20000);c.setReadTimeout(30000);
            c.setRequestProperty("User-Agent","NPR-GM-Android/0.3");
            c.setRequestProperty("Accept-Encoding","identity");
            if(offset>0)c.setRequestProperty("Range","bytes="+offset+"-");
            try{
                int s=c.getResponseCode();
                if(s==301||s==302||s==303||s==307||s==308){
                    String location=c.getHeaderField("Location");if(location==null)throw new IOException("redirect_missing");
                    u=new URL(u,location);c.disconnect();continue;
                }
                if(s!=200&&s!=206)throw new IOException("http_"+s);
                String encoding=c.getContentEncoding();
                if(encoding!=null&&!encoding.equalsIgnoreCase("identity"))throw new IOException("content_encoding");
                return c;
            }catch(Exception ex){c.disconnect();throw ex;}
        }
        throw new IOException("redirect_limit");
    }
    static String digest(File file,BooleanSupplier pause)throws Exception{
        MessageDigest d=MessageDigest.getInstance("SHA-256");
        try(InputStream in=new BufferedInputStream(new FileInputStream(file))){
            byte[] b=new byte[1024*1024];int n;
            while((n=in.read(b))!=-1){check(pause);d.update(b,0,n);}
        }
        StringBuilder s=new StringBuilder();for(byte b:d.digest())s.append(String.format(Locale.ROOT,"%02x",b&255));return s.toString();
    }
    static File acquire(File root,Entry e,BooleanSupplier pause,LongConsumer progress)throws Exception{
        if(!root.isDirectory()&&!root.mkdirs())throw new IOException("storage");
        File done=installed(root,e),part=partial(root,e);
        if(done.exists()){
            if(done.length()!=e.size||!digest(done,pause).equals(e.sha))throw new IOException("installed_checksum");
            progress.accept(e.size);return done;
        }
        long offset=part.length();
        if(offset>e.size)throw new IOException("partial_size");
        if(root.getUsableSpace()<e.size-offset+128L*1024*1024)throw new IOException("disk_space");
        if(offset<e.size){
            HttpURLConnection c=connect(e,offset,pause);
            try{
                int status=c.getResponseCode();
                if(status==206&&!validRange(c.getHeaderField("Content-Range"),offset,e.size))throw new IOException("range_mismatch");
                if(status==200)offset=0;
                long length=c.getContentLengthLong();
                if(length>=0&&length!=e.size-offset)throw new IOException("content_size");
                if(root.getUsableSpace()<e.size-offset+128L*1024*1024)throw new IOException("disk_space");
                try(InputStream in=new BufferedInputStream(c.getInputStream());FileOutputStream os=new FileOutputStream(part,offset>0)){
                    byte[] b=new byte[256*1024];long total=offset,last=0;int n;progress.accept(total);
                    try{
                        while((n=in.read(b))!=-1){
                            check(pause);if(n==0)continue;
                            if(n>e.size-total)throw new IOException("content_size");
                            os.write(b,0,n);total+=n;
                            long now=System.nanoTime();if(now-last>250000000L){progress.accept(total);last=now;}
                        }
                    }finally{os.getFD().sync();}
                    if(total!=e.size)throw new IOException("download_incomplete");
                }
            }finally{c.disconnect();}
        }
        check(pause);progress.accept(e.size);
        if(part.length()!=e.size||!digest(part,pause).equals(e.sha)){
            if(!part.delete())throw new IOException("checksum_delete_failed");
            throw new IOException("checksum_mismatch");
        }
        if(!part.renameTo(done))throw new IOException("install_rename_failed");
        return done;
    }
}
