package org.nprgm.client;

import android.util.AtomicFile;
import org.json.JSONObject;
import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import java.util.zip.*;

/** Read-only, immutable branch snapshots. No campaign contents in source or logs. */
final class Snapshot {
    static final long MAX_ZIP=512L*1024*1024, MAX_TREE=2L*1024*1024*1024;
    private static final int MAX_FILE=16*1024*1024;
    static String hex(byte[] b){StringBuilder s=new StringBuilder();for(byte x:b)s.append(String.format(Locale.ROOT,"%02x",x&255));return s.toString();}
    static String gitBlob(byte[] b)throws Exception{
        MessageDigest d=MessageDigest.getInstance("SHA-1");
        d.update(("blob "+b.length+"\0").getBytes(StandardCharsets.UTF_8));return hex(d.digest(b));
    }
    static String sha(JSONObject j)throws Exception{
        String s=j.getString("sha");if(!s.matches("[0-9a-f]{40}"))throw new IOException("invalid_revision");return s;
    }
    private static HttpURLConnection connect(URL url,String token)throws IOException {
        if(!"https".equals(url.getProtocol())||url.getPort()!=-1||url.getUserInfo()!=null)throw new IOException("invalid_origin");
        String host=url.getHost();if(!host.equals("api.github.com")&&!host.equals("codeload.github.com"))throw new IOException("invalid_origin");
        HttpURLConnection c=(HttpURLConnection)url.openConnection();
        c.setInstanceFollowRedirects(false);c.setConnectTimeout(20000);c.setReadTimeout(60000);
        c.setRequestMethod("GET");c.setRequestProperty("User-Agent","NPR-GM-Android/0.2");
        if(host.equals("api.github.com")){
            c.setRequestProperty("Accept","application/vnd.github+json");
            c.setRequestProperty("X-GitHub-Api-Version","2022-11-28");
            if(!token.isEmpty())c.setRequestProperty("Authorization","Bearer "+token);
        }
        return c;
    }
    private static byte[] read(InputStream in,int max)throws IOException{
        ByteArrayOutputStream o=new ByteArrayOutputStream();byte[] b=new byte[32768];int n;
        while((n=in.read(b))!=-1){if(n==0)continue;if(o.size()>(long)max-n)throw new IOException("file_limit");o.write(b,0,n);}return o.toByteArray();
    }
    private static JSONObject apiJson(EngineChoice engine,String path,String token)throws Exception{
        HttpURLConnection c=connect(new URL(engine.api()+path),token);
        try{
            int status=c.getResponseCode();if(status!=200)throw new IOException("github_http_"+status);
            try(InputStream in=c.getInputStream()){return new JSONObject(new String(read(in,MAX_FILE),StandardCharsets.UTF_8));}
        }finally{c.disconnect();}
    }
    static String revision(EngineChoice engine,String branch,String token)throws Exception{
        return sha(apiJson(engine,"/commits/"+URLEncoder.encode(branch,"UTF-8"),token));
    }
    private static void download(EngineChoice engine,String rev,String token,File out)throws Exception{
        if(!rev.matches("[0-9a-f]{40}"))throw new IOException("invalid_revision");
        HttpURLConnection c=connect(new URL(engine.api()+"/zipball/"+rev),token);
        try{
            int status=c.getResponseCode();
            if(status==302||status==301||status==307||status==303||status==308){
                String loc=c.getHeaderField("Location");if(loc==null)throw new IOException("missing_redirect");
                URL u=new URL(loc);if(!u.getHost().equals("codeload.github.com")||!u.getPath().startsWith("/sifiroth-gif/"+engine.repository+"/"))throw new IOException("invalid_redirect");
                c.disconnect();c=connect(u,"");status=c.getResponseCode();
            }
            if(status!=200)throw new IOException("github_http_"+status);
            try(InputStream in=c.getInputStream();FileOutputStream os=new FileOutputStream(out)){
                byte[] b=new byte[65536];long total=0;int n;
                while((n=in.read(b))!=-1){if(n==0)continue;total+=n;if(total>MAX_ZIP)throw new IOException("archive_limit");os.write(b,0,n);}
                os.getFD().sync();
            }
        }finally{c.disconnect();}
    }
    static final class Archive implements Closeable {
        final ZipFile zip; final Map<String,ZipEntry> files=new HashMap<>();
        Archive(File f)throws Exception{
            zip=new ZipFile(f);
            try{
                String root=null;long total=0;int count=0;byte[] b=new byte[65536];
                Enumeration<? extends ZipEntry> en=zip.entries();
                while(en.hasMoreElements()){
                    ZipEntry e=en.nextElement();String name=e.getName();int i=name.indexOf('/');
                    if(i<=0||name.indexOf('\\')>=0||name.startsWith("/")||name.indexOf('\0')>=0)throw new IOException("archive_path");
                    String r=name.substring(0,i);if(root==null)root=r;if(!root.equals(r))throw new IOException("archive_root");
                    String path=name.substring(i+1);
                    for(String part:path.split("/",-1))if(part.equals("..")||part.equals("."))throw new IOException("archive_path");
                    if(e.isDirectory())continue;
                    if(path.isEmpty()||files.put(path,e)!=null||++count>100000||e.getSize()<0||e.getSize()>MAX_TREE-total)throw new IOException("archive_limit");
                    long actual=0;CRC32 crc=new CRC32();
                    try(InputStream in=zip.getInputStream(e)){int n;while((n=in.read(b))!=-1){actual+=n;if(actual>e.getSize()||actual>MAX_TREE-total)throw new IOException("archive_limit");crc.update(b,0,n);}}
                    if(actual!=e.getSize()||crc.getValue()!=e.getCrc())throw new IOException("archive_crc");
                    total+=actual;
                }
            }catch(Exception e){zip.close();throw e;}
        }
        byte[] get(String path)throws Exception{
            ZipEntry e=files.get(path);if(e==null)throw new IOException("required_file_missing");
            try(InputStream in=zip.getInputStream(e)){return read(in,MAX_FILE);}
        }
        void require(String... paths)throws Exception{for(String p:paths)if(!files.containsKey(p))throw new IOException("required_file_missing");}
        @Override public void close()throws IOException{zip.close();}
    }
    static JSONObject json(byte[] b)throws Exception{return new JSONObject(new String(b,StandardCharsets.UTF_8));}
    static boolean noErrors(JSONObject j,String key)throws Exception{
        if(!j.has(key))return true;
        return j.get(key) instanceof org.json.JSONArray && j.getJSONArray(key).length()==0;
    }
    static JSONObject validate(Archive main,Archive state,String code,String rev)throws Exception{
        main.require("AGENTS.md","campaigns/shiki/GM_CORE.md","campaigns/shiki/SHIKI.md","rpg_engine/overlay.py","rpg_engine/preflight.py");
        state.require("recovery/NEXT.json","recovery/TURN.json","recovery/GM_BRIEF.json","memory/INDEX.md","memory/CANON.md");
        byte[] turnBytes=state.get("recovery/TURN.json");JSONObject n=json(state.get("recovery/NEXT.json")),t=json(turnBytes);
        if(!"npr-next/1".equals(n.getString("schema"))||!"npr-turn/2".equals(t.getString("schema")))throw new IOException("unknown_schema");
        int archiveCount=0,turnCount=0;for(String f:state.files.keySet()){if(f.startsWith("archive/"))archiveCount++;if(f.startsWith("archive/turns/"))turnCount++;}
        if(archiveCount==0||turnCount==0)throw new IOException("history_missing");
        boolean coherent=n.getString("cursor").equals(t.getString("id"))&&n.getString("turn_file").equals(gitBlob(turnBytes))
            &&noErrors(n,"fold_errors")&&noErrors(n,"state_errors");
        JSONObject summary=new JSONObject().put("code",code).put("state",rev).put("cursor",n.getString("cursor"))
            .put("coherent",coherent).put("code_files",main.files.size()).put("state_files",state.files.size())
            .put("archive_files",archiveCount).put("turn_files",turnCount);
        if(coherent)summary.put("last_reply",t.getString("gm"));
        return summary;
    }
    static JSONObject sync(EngineChoice engine,File root,String token)throws Exception{
        validateToken(token);
        String code=revision(engine,"main",token);
        String rev=revision(engine,engine.branch,token);
        String rng=engine==EngineChoice.BLEACH?revision(engine,"rng-live",token):"";
        File dest=new File(root,UUID.randomUUID().toString());
        if(!dest.mkdirs())throw new IOException("storage");
        boolean ok=false;
        try{
            File main=new File(dest,"main.zip"),state=new File(dest,"state.zip");
            download(engine,code,token,main);
            download(engine,rev,token,state);
            JSONObject summary;
            try(Archive a=new Archive(main);Archive b=new Archive(state)){
                if(engine==EngineChoice.SHIKI){
                    summary=validate(a,b,code,rev);
                }else{
                    a.require("game_state_restore.py","gm_scene_gate.py","manifests/ACTIVE_BASELINE.json");
                    b.require("INDEX.json","published/HEAD.sqlite");
                    File journal=new File(dest,"rng.zip");
                    download(engine,rng,token,journal);
                    try(Archive c=new Archive(journal)){c.require("rng_journal.json");}
                    summary = new JSONObject().put("code",code).put("state",rev).put("rng",rng).put("coherent",true);
                }
            }
            summary.put("snapshot_dir",dest.getName());
            if(!summary.getBoolean("coherent"))throw new IOException("cursor_not_folded_or_errors");
            AtomicFile pointer=new AtomicFile(new File(root,"current.json"));
            FileOutputStream os=pointer.startWrite();
            try{os.write(summary.toString().getBytes(StandardCharsets.UTF_8));pointer.finishWrite(os);}
            catch(Exception e){pointer.failWrite(os);throw e;}
            ok=true;
            return summary;
        }finally{
            if(!ok){File[] children=dest.listFiles();if(children!=null)for(File f:children)f.delete();dest.delete();}
        }
    }

    static void validateToken(String token)throws IOException{
        if(token.length()>512||token.indexOf('\r')>=0||token.indexOf('\n')>=0)throw new IOException("invalid_token");
    }

    static void restoreCode(EngineChoice engine,String revision,String token,File out)throws Exception{
        validateToken(token);
        if(!revision.matches("[0-9a-f]{40}"))throw new IOException("invalid_revision");
        String head=revision(engine,"main",token);
        if(!head.equals(revision)){
            JSONObject check=apiJson(engine,"/compare/"+revision+"..."+head+"?per_page=1",token);
            boolean ancestor="ahead".equals(check.optString("status"))&&
                revision.equals(check.getJSONObject("merge_base_commit").getString("sha"));
            if(!ancestor)throw new IOException("trusted_code_required");
        }
        download(engine,revision,token,out);
        try(Archive archive=new Archive(out)){
            archive.require(engine==EngineChoice.SHIKI?"rpg_engine/hot.py":"game_state_restore.py");
        }
    }
    static JSONObject current(File root)throws Exception{
        AtomicFile a=new AtomicFile(new File(root,"current.json"));
        try(FileInputStream in=a.openRead()){return json(read(in,MAX_FILE));}
    }
}
