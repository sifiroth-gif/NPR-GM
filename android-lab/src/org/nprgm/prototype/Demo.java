package org.nprgm.prototype;

/** Scripted synthetic UI demo, not NPR rules or AI inference. */
public final class Demo {
    public static final String TITLE = "Последний свет";
    public static final String OPEN = "В башне смотрителя гаснет последний фонарь. За дверью слышно, как ветер треплет цепь. Смотритель держит ключ в ладони. «До смены караула пять минут. Решайте, пока дверь ещё открыта».";
    public static final class State {
        public final int turn, minute;
        public final boolean clue, closed;
        public State(int turn,int minute,boolean clue,boolean closed) {
            if(turn<0 || minute<0) throw new IllegalArgumentException("state");
            this.turn=turn;this.minute=minute;this.clue=clue;this.closed=closed;
        }
    }
    public static final class Result {
        public final State state; public final String action, scene;
        Result(State state,String action,String scene){this.state=state;this.action=action;this.scene=scene;}
    }
    public static Result step(State s, String action) {
        if(s.closed) throw new IllegalArgumentException("closed");
        int cost; boolean clue=s.clue; String scene;
        switch(action) {
            case "Осмотреть фонарь":
                if(clue) throw new IllegalArgumentException("already inspected");
                cost=2; clue=true; scene="На стекле видна тонкая трещина. Масла почти нет. Смотритель замечает взгляд и молча ставит фонарь на подоконник."; break;
            case "Спросить о карауле":
                cost=1; scene="«Смена приходит с восточной лестницы», — отвечает смотритель. «У меня приказ запереть дверь, даже если никто не придёт»."; break;
            case "Подождать три минуты":
                cost=3; scene="Ветер на мгновение стихает. Смотритель прислушивается к лестнице."; break;
            default: throw new IllegalArgumentException("unsupported action");
        }
        int minute=s.minute+cost; boolean closed=minute>=5;
        if(closed) scene+=" Смотритель сверяется с часами и запирает дверь. Смена ещё не пришла. Причина задержки неизвестна.";
        return new Result(new State(s.turn+1,minute,clue,closed),action,scene);
    }
}
