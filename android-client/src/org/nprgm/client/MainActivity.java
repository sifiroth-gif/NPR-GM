package org.nprgm.client;

import android.app.*;
import android.content.*;
import android.graphics.Color;
import android.net.Uri;
import android.os.*;
import android.provider.OpenableColumns;
import android.database.Cursor;
import android.text.InputType;
import android.widget.*;
import android.view.*;
import org.json.JSONObject;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.concurrent.*;
import java.util.Locale;

public final class MainActivity extends Activity {
 static final int PICK=91;
 final ExecutorService worker=Executors.newSingleThreadExecutor();
 static final java.util.concurrent.atomic.AtomicBoolean busy=new java.util.concurrent.atomic.AtomicBoolean(false);
 LinearLayout content; TextView status; EditText prompt; Button syncButton,probeButton,pickButton;
 File root; boolean gone=false;
 @Override public void onCreate(Bundle b){
  super.onCreate(b);root=new File(getNoBackupFilesDir(),"snapshots");root.mkdirs();
  ScrollView scroll=new ScrollView(this);content=new LinearLayout(this);content.setOrientation(1);
  int pad=(int)(18*getResources().getDisplayMetrics().density);content.setPadding(pad,pad,pad,pad);
  if(Build.VERSION.SDK_INT>=35)content.setOnApplyWindowInsetsListener((v,i)->{
   android.graphics.Insets a=i.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout());
   v.setPadding(pad+a.left,pad+a.top,pad+a.right,pad+a.bottom);return i;});
  scroll.addView(content);setContentView(scroll);
  title("NPR-GM 0.2");text("Экспериментальный клиент кампании • импорт только для чтения");
  title("1 · GitHub и сохранение");
  text("sifiroth-gif/NPR • main + game-state/shiki. Снимки всех файлов обеих веток хранятся только в закрытой памяти приложения.");
  status=text("");refresh();
  syncButton=button("Подключить GitHub / обновить снимок",this::auth);
  title("2 · Локальная Qwen");
  text("Вычисления на устройстве через llama.cpp. Проверка модели отдельно от кампании; история и скрытые данные не отправляются модели на этом этапе.");
  pickButton=button("Выбрать локальный GGUF",this::pick);
  text(getPreferences(0).getString("name","Файл не выбран"));
  prompt=new EditText(this);prompt.setText("Кратко опиши заснеженную горную тропу.");prompt.setMinLines(2);content.addView(prompt);
  probeButton=button("Проверить генерацию Qwen",this::probe);
  text("Игровой ход заблокирован до интеграции original overlay/preflight и безопасной записи. Прототип не изменяет живое сохранение.");
  enabled(!busy.get());
 }
 TextView text(String s){TextView t=new TextView(this);t.setText(s);t.setTextSize(15);t.setPadding(0,8,0,8);content.addView(t);return t;}
 void title(String s){TextView t=text(s);t.setTextSize(23);t.setTextColor(0xffd5b17b);}
 Button button(String s,Runnable r){Button b=new Button(this);b.setText(s);b.setAllCaps(false);b.setOnClickListener(v->r.run());content.addView(b);return b;}
 void enabled(boolean e){if(syncButton!=null)syncButton.setEnabled(e);if(pickButton!=null)pickButton.setEnabled(e);if(probeButton!=null)probeButton.setEnabled(e);}
 void refresh(){
  try{
   JSONObject s=Snapshot.current(root);status.setText("Импортирован курсор "+s.getString("cursor")+"\nАрхивных файлов: "+s.getInt("archive_files")+"; файлов ходов: "+s.getInt("turn_files")+"\n\nПоследний сохранённый ответ:\n"+s.getString("last_reply"));
  }catch(Exception e){status.setText("Снимок ещё не импортирован.");}
 }
 void auth(){
  EditText token=new EditText(this);token.setInputType(InputType.TYPE_CLASS_TEXT|InputType.TYPE_TEXT_VARIATION_PASSWORD);
  token.setHint("Fine-grained token: Contents read-only");
  AlertDialog d=new AlertDialog.Builder(this).setTitle("Доступ к NPR").setMessage("Для закрытого репозитория нужен токен только для чтения NPR. Не присылай его в чат. В приложении токен не сохраняется. Для открытого репозитория можно оставить поле пустым.")
   .setView(token).setNegativeButton("Отмена",null).setPositiveButton("Импорт",(a,w)->{
    String value=token.getText().toString().trim();token.setText("");sync(value);
   }).create();d.getWindow().setFlags(WindowManager.LayoutParams.FLAG_SECURE,WindowManager.LayoutParams.FLAG_SECURE);d.show();
 }
 void sync(String token){
  if(!busy.compareAndSet(false,true))return;enabled(false);status.setText("Получение снимков GitHub…");
  worker.execute(()->{
   String error=null;try{Snapshot.sync(root,token);}catch(Exception e){
    String m=e.getMessage();error=m!=null&&m.matches("(github_http_[0-9]+|cursor_not_folded_or_errors|history_missing|required_file_missing|archive_[a-z]+|invalid_[a-z]+|storage|file_limit|unknown_schema)")?m:"sync_failed";
   }
   String result=error;busy.set(false);runOnUiThread(()->{if(gone)return;enabled(true);refresh();if(result!=null)Toast.makeText(this,"Импорт не принят: "+result,Toast.LENGTH_LONG).show();});
  });
 }
 void pick(){
  Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT);i.setType("*/*");i.addCategory(Intent.CATEGORY_OPENABLE);
  i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);startActivityForResult(i,PICK);
 }
 @Override protected void onActivityResult(int request,int result,Intent data){
  super.onActivityResult(request,result,data);if(request!=PICK||result!=RESULT_OK||data==null||data.getData()==null)return;
  Uri uri=data.getData();String name=null;
  try(Cursor c=getContentResolver().query(uri,new String[]{OpenableColumns.DISPLAY_NAME},null,null,null)){if(c!=null&&c.moveToFirst())name=c.getString(0);}catch(Exception ignored){}
  if(name==null||!name.toLowerCase(Locale.ROOT).endsWith(".gguf")){Toast.makeText(this,"Требуется файл GGUF",Toast.LENGTH_LONG).show();return;}
  try{
   getContentResolver().takePersistableUriPermission(uri,Intent.FLAG_GRANT_READ_URI_PERMISSION);
   String old=getPreferences(0).getString("uri","");
   if(!old.isEmpty()&&!old.equals(uri.toString()))try{getContentResolver().releasePersistableUriPermission(Uri.parse(old),Intent.FLAG_GRANT_READ_URI_PERMISSION);}catch(Exception ignored){}
   getPreferences(0).edit().putString("uri",uri.toString()).putString("name",name).apply();
   Toast.makeText(this,"Выбран "+name,Toast.LENGTH_LONG).show();
  }catch(Exception e){Toast.makeText(this,"Нет постоянного доступа к файлу",Toast.LENGTH_LONG).show();}
 }
 void probe(){
  String uri=getPreferences(0).getString("uri",""),q=prompt.getText().toString();
  if(uri.isEmpty()||q.trim().isEmpty()||q.length()>4000||q.contains("<|")||q.contains("<think>")||q.contains("</think>")){Toast.makeText(this,"Выбери GGUF и введи обычный тестовый запрос.",Toast.LENGTH_LONG).show();return;}
  if(!busy.compareAndSet(false,true))return;enabled(false);
  TextView result=text("Загрузка модели и локальная генерация…");
  worker.execute(()->{
   String out;
   try(android.os.ParcelFileDescriptor fd=getContentResolver().openFileDescriptor(Uri.parse(uri),"r")){
    if(fd==null)throw new IOException("model_open_failed");
    // Explicit Qwen diagnostic framing, not the verified game template transport.
    String rendered="<|im_start|>system\nОтвечай на русском языке.<|im_end|>\n<|im_start|>user\n"+q+"<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n";
    out=new String(LocalQwen.generate(fd.getFd(),rendered.getBytes(StandardCharsets.UTF_8),192),StandardCharsets.UTF_8);
   }catch(Throwable e){out="Локальный запуск не подтверждён: "+e.getClass().getSimpleName();}
   String value=out;busy.set(false);runOnUiThread(()->{if(!gone){result.setText(value);enabled(true);}});
  });
 }
 @Override protected void onDestroy(){gone=true;worker.shutdown();super.onDestroy();}
}
