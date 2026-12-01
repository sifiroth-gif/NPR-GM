package org.nprgm.client;

import org.json.*;
import java.net.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;

final class Discovery {
 static final int MAX=8*1024*1024;
 static final String HF="https://huggingface.co", GH="https://api.github.com";
 static String enc(String x)throws Exception{return URLEncoder.encode(x,"UTF-8").replace("+","%20");}
 static boolean repoId(String s){return s.matches("[A-Za-z0-9._-]{1,100}/[A-Za-z0-9._-]{1,100}")&&!s.contains("..");}
 static boolean fileName(String s){return s.matches("[A-Za-z0-9_.-]{1,200}\\.gguf")&&!s.contains("..")&&!s.toLowerCase(Locale.ROOT).contains("mmproj")&&!s.matches(".*-[0-9]{5}-of-[0-9]{5}\\.gguf");}
 static boolean digest(String s){return s.matches("[0-9a-f]{64}");}
 static Object fetch(String url)throws Exception{
  URL u=new URL(url);if(!"https".equals(u.getProtocol())||u.getUserInfo()!=null||u.getPort()!=-1||!(u.getHost().equals("huggingface.co")||u.getHost().equals("api.github.com")))throw new IOException("search_origin");
  HttpURLConnection c=(HttpURLConnection)u.openConnection();c.setInstanceFollowRedirects(false);
  c.setConnectTimeout(15000);c.setReadTimeout(30000);c.setRequestProperty("User-Agent","NPR-GM/0.4");
  c.setRequestProperty("Accept","application/json");
  try{
   int status=c.getResponseCode();if(status!=200)throw new IOException("HTTP "+status);
   try(InputStream in=c.getInputStream();ByteArrayOutputStream out=new ByteArrayOutputStream()){
    byte[] b=new byte[16384];int n;while((n=in.read(b))!=-1){if(out.size()+n>MAX)throw new IOException("search_limit");out.write(b,0,n);}
    return new JSONTokener(new String(out.toByteArray(),StandardCharsets.UTF_8)).nextValue();
   }
  }finally{c.disconnect();}
 }
 static List<String> search(String query,boolean github)throws Exception{
  if(query.trim().isEmpty()||query.length()>100)throw new IOException("search_query");
  JSONArray arr=github?((JSONObject)fetch(GH+"/search/repositories?q="+enc(query+" gguf")+"&per_page=25")).getJSONArray("items"):
    (JSONArray)fetch(HF+"/api/models?search="+enc(query)+"&filter=gguf&limit=25&sort=downloads&direction=-1");
  ArrayList<String> r=new ArrayList<>();
  for(int i=0;i<arr.length();i++){
   JSONObject x=arr.getJSONObject(i);String id=x.optString(github?"full_name":"id");
   if(repoId(id)&&!x.optBoolean("private")&&!r.contains(id))r.add(id);
  }
  return r;
 }
 static void add(List<ModelCatalog.Entry> out,String repo,String name,String url,String sha,long size,String license){
  if(!fileName(name)||!digest(sha)||size<1024*1024||size>32L*1024*1024*1024)return;
  String id="sha-"+sha;
  for(ModelCatalog.Entry e:out)if(e.id.equals(id))return;
  String label=repo+" / "+name+" · "+String.format(Locale.ROOT,"%.2f ГБ",size/1e9)+" · лицензия: "+license;
  out.add(new ModelCatalog.Entry(id,label,url,sha,size));
 }
 static List<ModelCatalog.Entry> files(String id,boolean github)throws Exception{
  if(!repoId(id))throw new IOException("repo_id");
  List<ModelCatalog.Entry> result=new ArrayList<>();
  if(github){
   JSONObject info=(JSONObject)fetch(GH+"/repos/"+id);if(info.optBoolean("private"))throw new IOException("private_repo");
   JSONObject lic=info.optJSONObject("license");String license=lic==null?"не указана":lic.optString("spdx_id","не указана");
   JSONArray releases=(JSONArray)fetch(GH+"/repos/"+id+"/releases?per_page=10");
   for(int i=0;i<releases.length();i++){
    JSONObject release=releases.getJSONObject(i);if(release.optBoolean("draft")||release.optBoolean("prerelease"))continue;
    JSONArray assets=release.optJSONArray("assets");if(assets==null)continue;
    for(int k=0;k<assets.length();k++){
     JSONObject x=assets.getJSONObject(k);String url=x.optString("browser_download_url"),sha=x.optString("digest");
     if(!"uploaded".equals(x.optString("state"))||!url.startsWith("https://github.com/"+id+"/releases/download/")||!sha.startsWith("sha256:"))continue;
     add(result,id,x.optString("name"),url,sha.substring(7),x.optLong("size"),license+" (репозиторий)");
    }
   }
  }else{
   JSONObject info=(JSONObject)fetch(HF+"/api/models/"+id+"?blobs=true");
   if(info.optBoolean("private")||!Boolean.FALSE.equals(info.opt("gated")))throw new IOException("gated_or_private");
   String revision=info.optString("sha");if(!revision.matches("[0-9a-f]{40}"))throw new IOException("revision");
   String license="не указана";JSONArray tags=info.optJSONArray("tags");
   if(tags!=null)for(int i=0;i<tags.length();i++){String tag=tags.optString(i);if(tag.startsWith("license:")){license=tag.substring(8);break;}}
   JSONArray siblings=info.optJSONArray("siblings");if(siblings==null)return result;
   for(int i=0;i<siblings.length();i++){
    JSONObject x=siblings.getJSONObject(i),lfs=x.optJSONObject("lfs");if(lfs==null)continue;
    String name=x.optString("rfilename");
    if(!fileName(name))continue;
    add(result,id,name,HF+"/"+id+"/resolve/"+revision+"/"+enc(name),lfs.optString("sha256"),lfs.optLong("size",x.optLong("size")),license);
   }
  }
  result.sort(Comparator.comparingLong(x->x.size));
  return result.size()>80?new ArrayList<>(result.subList(0,80)):result;
 }
}
