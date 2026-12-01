package org.nprgm.prototype;

import android.app.Activity;
import android.app.AlertDialog;
import android.content.ContentValues;
import android.content.Intent;
import android.database.Cursor;
import android.database.sqlite.SQLiteDatabase;
import android.database.sqlite.SQLiteOpenHelper;
import android.graphics.Color;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Bundle;
import android.provider.OpenableColumns;
import android.view.Gravity;
import android.view.View;
import android.widget.*;
import java.util.ArrayList;

public final class MainActivity extends Activity {
    private static final int PICK=91;
    private static final int BG=0xff12171c, PANEL=0xff202932, INK=0xffe6e9ec, MUTED=0xffa4b3bd, GOLD=0xffd5b17b;
    private LinearLayout root, content;
    private ScrollView scroll;
    private Store store;
    private int tab=0;
    @Override public void onCreate(Bundle b) {
        super.onCreate(b);
        store=new Store();
        if(b!=null) tab=b.getInt("tab",0);
        getWindow().setStatusBarColor(BG);
        getWindow().setNavigationBarColor(BG);
        show();
    }
    @Override public void onSaveInstanceState(Bundle b){super.onSaveInstanceState(b);b.putInt("tab",tab);}
    @Override public void onDestroy(){if(store!=null)store.close();super.onDestroy();}
    private int dp(float v){return (int)(v*getResources().getDisplayMetrics().density+0.5f);}
    private GradientDrawable shape(int color,int radius){
        GradientDrawable d=new GradientDrawable();d.setColor(color);d.setCornerRadius(dp(radius));return d;
    }
    private TextView label(String text,int sp,int color,boolean bold){
        TextView t=new TextView(this);t.setText(text);t.setTextSize(sp);t.setTextColor(color);
        t.setLineSpacing(dp(3),1f);if(bold)t.setTypeface(Typeface.DEFAULT,Typeface.BOLD);return t;
    }
    private void addText(String s,int size,int color,boolean bold){
        TextView v=label(s,size,color,bold);
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.setMargins(0,0,0,dp(12));content.addView(v,p);
    }
    private Button button(String text,Runnable run){
        Button b=new Button(this);b.setText(text);b.setAllCaps(false);b.setTextSize(15);b.setTextColor(INK);
        b.setBackground(shape(PANEL,12));b.setMinHeight(dp(48));b.setPadding(dp(12),dp(10),dp(12),dp(10));b.setOnClickListener(v->run.run());return b;
    }
    private void addButton(String text,Runnable run){
        LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(-1,-2);p.setMargins(0,0,0,dp(8));content.addView(button(text,run),p);
    }
    private void show(){
        root=new LinearLayout(this);root.setOrientation(1);root.setBackgroundColor(BG);
        root.setPadding(dp(18),dp(12),dp(18),dp(10));
        if(android.os.Build.VERSION.SDK_INT>=35) root.setOnApplyWindowInsetsListener((v,i)->{
            android.graphics.Insets a=i.getInsets(android.view.WindowInsets.Type.systemBars()|android.view.WindowInsets.Type.displayCutout());
            v.setPadding(dp(18)+a.left,dp(12)+a.top,dp(18)+a.right,dp(10)+a.bottom);return i;
        });
        setContentView(root);
        root.addView(label("NPR-GM",28,INK,true));root.addView(label("LAB / 0.1  •  ЛОКАЛЬНЫЙ ПРОТОТИП",11,GOLD,true));
        LinearLayout tabs=new LinearLayout(this);tabs.setGravity(Gravity.CENTER);
        String[] names={"Сцена","Хроника","Модель"};
        for(int i=0;i<names.length;i++){final int index=i;Button b=button(names[i],()->{tab=index;show();});if(tab==i)b.setTextColor(GOLD);
            LinearLayout.LayoutParams p=new LinearLayout.LayoutParams(0,dp(46),1);p.setMargins(dp(2),dp(12),dp(2),dp(12));tabs.addView(b,p);}
        root.addView(tabs);
        scroll=new ScrollView(this);scroll.setFillViewport(true);content=new LinearLayout(this);content.setOrientation(1);
        scroll.addView(content);root.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));
        if(tab==0) scene();else if(tab==1) history();else model();
    }
    private void scene(){
        Demo.State s=store.state();
        addText("СЦЕНАРНАЯ ДЕМОНСТРАЦИЯ · БЕЗ ИИ",12,GOLD,true);
        addText(Demo.TITLE,25,INK,true);
        addText("Ход "+s.turn+"   /   "+s.minute+" мин   /   "+(s.closed?"Дверь заперта":"Дверь открыта"),14,MUTED,true);
        addText(store.latest(),18,INK,false);
        if(s.clue)addText("Наблюдение: трещина в стекле, мало масла.",14,MUTED,false);
        if(!s.closed){
            addText("ДЕЙСТВИЕ ИГРОКА",12,GOLD,true);
            if(!s.clue)addButton("Осмотреть фонарь",()->act("Осмотреть фонарь"));
            addButton("Спросить о карауле",()->act("Спросить о карауле"));
            addButton("Подождать три минуты",()->act("Подождать три минуты"));
        }else addText("Демонстрация завершена. Все ходы доступны в хронике.",15,MUTED,false);
        addText("Время и исходы задаются тестовым сценарием. Свободный ввод и Qwen пока не подключены.",13,MUTED,false);
        addButton("Начать заново",()->new AlertDialog.Builder(this).setTitle("Сбросить демонстрацию?")
            .setMessage("Будут удалены только ходы этой тестовой сцены.").setNegativeButton("Отмена",null)
            .setPositiveButton("Сбросить",(d,w)->{store.reset();show();}).show());
    }
    private void act(String action){
        try{store.append(action);show();}catch(RuntimeException e){Toast.makeText(this,"Ход не сохранён. Повторите после проверки.",Toast.LENGTH_LONG).show();}
    }
    private void history(){
        addText("Локальная хроника",23,INK,true);
        addText("Ходы сохраняются в SQLite и остаются после закрытия приложения.",14,MUTED,false);
        addText("0 · Начало",14,GOLD,true);addText(Demo.OPEN,17,INK,false);
        try(Cursor c=store.getReadableDatabase().query("turns",null,null,null,null,null,"turn ASC")){
            while(c.moveToNext()){
                addText(c.getInt(0)+" · "+c.getInt(1)+" мин · "+c.getString(4),14,GOLD,true);
                addText(c.getString(5),17,INK,false);
            }
        }
    }
    private void model(){
        addText("Qwen3.5",24,INK,true);
        addText("Runtime не подключён",16,GOLD,true);
        addText("Можно выбрать локальный GGUF через системный диалог Android. Файл не копируется и не загружается в память. Это проверка выбора файла, не запуск нейросети.",16,INK,false);
        String name=getPreferences(0).getString("model_name","Файл не выбран");
        addText(name,15,MUTED,true);
        addButton("Выбрать GGUF",()->{
            Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT);i.setType("*/*");i.addCategory(Intent.CATEGORY_OPENABLE);
            i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);
            startActivityForResult(i,PICK);
        });
        addText("Нет сетевых разрешений. Нет облачного API. Нет доступа к игровым репозиториям.",14,MUTED,false);
    }
    @Override protected void onActivityResult(int request,int result,Intent data){
        super.onActivityResult(request,result,data);
        if(request!=PICK||result!=RESULT_OK||data==null||data.getData()==null)return;
        Uri uri=data.getData();String name=null;
        try(Cursor c=getContentResolver().query(uri,new String[]{OpenableColumns.DISPLAY_NAME},null,null,null)){
            if(c!=null&&c.moveToFirst())name=c.getString(0);
        }catch(RuntimeException e){name=null;}
        if(name==null||!name.toLowerCase(java.util.Locale.ROOT).endsWith(".gguf")){
            Toast.makeText(this,"Выберите файл .gguf",Toast.LENGTH_LONG).show();return;
        }
        try{
            getContentResolver().takePersistableUriPermission(uri,Intent.FLAG_GRANT_READ_URI_PERMISSION);
            String old=getPreferences(0).getString("model_uri","");
            if(!old.isEmpty()&&!old.equals(uri.toString())){
                try{getContentResolver().releasePersistableUriPermission(Uri.parse(old),Intent.FLAG_GRANT_READ_URI_PERMISSION);}
                catch(SecurityException ignored){}
            }
            getPreferences(0).edit().putString("model_name",name).putString("model_uri",uri.toString()).apply();
            show();
        }catch(SecurityException e){Toast.makeText(this,"Поставщик файла не разрешил постоянный доступ.",Toast.LENGTH_LONG).show();}
    }
    final class Store extends SQLiteOpenHelper {
        Store(){super(MainActivity.this,"demo.db",null,1);}
        @Override public void onCreate(SQLiteDatabase db){db.execSQL("CREATE TABLE turns(turn INTEGER PRIMARY KEY, minute INTEGER NOT NULL, clue INTEGER NOT NULL, closed INTEGER NOT NULL, action TEXT NOT NULL, scene TEXT NOT NULL)");}
        @Override public void onUpgrade(SQLiteDatabase db,int old,int now){throw new IllegalStateException("unknown schema");}
        Demo.State state(){return state(getReadableDatabase());}
        Demo.State state(SQLiteDatabase db){
            try(Cursor c=db.query("turns",new String[]{"turn","minute","clue","closed"},null,null,null,null,"turn DESC","1")){
                if(c.moveToFirst())return new Demo.State(c.getInt(0),c.getInt(1),c.getInt(2)!=0,c.getInt(3)!=0);
                return new Demo.State(0,0,false,false);
            }
        }
        String latest(){
            try(Cursor c=getReadableDatabase().query("turns",new String[]{"scene"},null,null,null,null,"turn DESC","1")){
                return c.moveToFirst()?c.getString(0):Demo.OPEN;
            }
        }
        void append(String action){
            SQLiteDatabase db=getWritableDatabase();db.beginTransaction();
            try{
                Demo.Result r=Demo.step(state(db),action);
                ContentValues v=new ContentValues();v.put("turn",r.state.turn);v.put("minute",r.state.minute);
                v.put("clue",r.state.clue?1:0);v.put("closed",r.state.closed?1:0);v.put("action",r.action);v.put("scene",r.scene);
                db.insertOrThrow("turns",null,v);db.setTransactionSuccessful();
            }finally{db.endTransaction();}
        }
        void reset(){getWritableDatabase().delete("turns",null,null);}
    }
}
