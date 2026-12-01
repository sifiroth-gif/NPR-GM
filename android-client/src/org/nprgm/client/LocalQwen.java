package org.nprgm.client;
final class LocalQwen {
    static { System.loadLibrary("npr_llama"); }
    static native byte[] generateChat(int fd,byte[] system,byte[] user,int limit,int window,int threads,float temperature);
}
