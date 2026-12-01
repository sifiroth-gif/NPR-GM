package org.nprgm.prototype;
public final class DemoTest {
    private static void check(boolean c){if(!c)throw new AssertionError();}
    public static void main(String[] args){
        Demo.State s=new Demo.State(0,0,false,false);
        Demo.Result a=Demo.step(s,"Осмотреть фонарь");check(a.state.minute==2&&a.state.clue&&!a.state.closed);
        check(s.turn==0&&!s.clue);
        try{Demo.step(a.state,"Осмотреть фонарь");throw new AssertionError();}catch(IllegalArgumentException expected){}
        Demo.Result b=Demo.step(a.state,"Подождать три минуты");check(b.state.minute==5&&b.state.closed&&b.state.turn==2);
        try{Demo.step(b.state,"Спросить о карауле");throw new AssertionError();}catch(IllegalArgumentException expected){}
        try{Demo.step(s,"Произвольный ход");throw new AssertionError();}catch(IllegalArgumentException expected){}
        System.out.println("Demo transition checks OK");
    }
}
