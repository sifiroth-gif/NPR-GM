package org.nprgm.client;
import java.io.*;
import java.net.*;
public final class CatalogTest {
 static void check(boolean b){if(!b)throw new AssertionError();}
 public static void main(String[] args)throws Exception{
  check(ModelCatalog.validRange("bytes 5-9/10",5,10));
  check(!ModelCatalog.validRange("bytes 4-9/10",5,10));
  check(!ModelCatalog.validRange("bytes 5-8/10",5,10));
  check(ModelCatalog.allowed(new URL("https://huggingface.co/a")));
  check(ModelCatalog.allowed(new URL("https://cas-bridge.xethub.hf.co/a")));
  check(!ModelCatalog.allowed(new URL("http://huggingface.co/a")));
  check(!ModelCatalog.allowed(new URL("https://huggingface.co.evil.example/a")));
  check(!ModelCatalog.allowed(new URL("https://user@huggingface.co/a")));
  File f=File.createTempFile("catalog","test");
  try{try(FileOutputStream s=new FileOutputStream(f)){s.write(new byte[]{97,98,99});}
   check(ModelCatalog.digest(f,()->false).equals("ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"));
   try{ModelCatalog.digest(f,()->true);throw new AssertionError();}catch(InterruptedIOException expected){}
  }finally{f.delete();}
  System.out.println("Catalog range, origin and digest checks OK");
 }
}
