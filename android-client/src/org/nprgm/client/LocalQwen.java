package org.nprgm.client;
final class LocalQwen {
    static { System.loadLibrary("npr_llama"); }
    static native byte[] generate(int fd,byte[] renderedPrompt,int limit);
}
