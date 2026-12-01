package org.nprgm.client;

import android.app.*;
import android.content.*;
import android.content.res.AssetFileDescriptor;
import android.graphics.Color;
import android.net.Uri;
import android.os.*;
import android.provider.OpenableColumns;
import android.database.Cursor;
import android.text.InputType;
import android.view.*;
import android.widget.*;
import org.json.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.AtomicBoolean;

public final class MainActivity extends Activity {
 static final int PICK=91,EXPORT=92,RESTORE=93,PORTABLE_RESTORE=94;
 static final String PICK_GM="pick_gm";
 static final int BG=0xff11161a,INK=0xfff0eee7,GOLD=0xffdfb777,MUTED=0xffaeb9bd;
 static final AtomicBoolean BUSY=new AtomicBoolean(false);
 final ExecutorService worker=Executors.newSingleThreadExecutor();
 final List<View> controls=new ArrayList<>();
 final List<ModelCatalog.Entry> entries=new ArrayList<>();
 File root,modelRoot; Campaign campaigns;
 private SharedPreferences preferences;
 LinearLayout content; TextView status; ProgressBar progress; Button pauseButton;
 EditText action; Spinner models; int page=0;
 volatile boolean gone=false,pause=false; boolean downloading=false;
 String activeId="",draftId="",draftPlayer="",draftGm="",pendingAction="",exportId="";
 int draftSeq=-1;

 static SharedPreferences campaignPreferences(Context context){
  // Match Activity.getPreferences even when the application ID differs from the Java namespace.
  String name=new ComponentName(context,MainActivity.class).getShortClassName();
  return context.getSharedPreferences(name.startsWith(".")?name.substring(1):name,MODE_PRIVATE);
 }

 @Override public void onCreate(Bundle b){
  super.onCreate(b);
  preferences=campaignPreferences(this);
  getWindow().setStatusBarColor(BG);getWindow().setNavigationBarColor(BG);
  root=new File(getNoBackupFilesDir(),"snapshots");root.mkdirs();
  modelRoot=new File(getNoBackupFilesDir(),"models");modelRoot.mkdirs();
  campaigns=new Campaign(new File(getNoBackupFilesDir(),"campaigns"),root);
  activeId=preferences.getString("campaign","");
  page=isModelPicker()?1:0;
  loadModels();
  show(page);
  if(!isModelPicker()) worker.execute(()->PortableWorlds.cleanDeleted(this));
 }
 @Override protected void onNewIntent(Intent intent){
  super.onNewIntent(intent);setIntent(intent);show(isModelPicker()?1:0);
 }
 @Override protected void onResume(){
  super.onResume();if(page==0&&content!=null&&!BUSY.get())show(0);
 }
 int dp(int x){return (int)(x*getResources().getDisplayMetrics().density+.5f);}
 void loadModels(){
  entries.clear();entries.addAll(Arrays.asList(ModelCatalog.ENTRIES));
  try{
   JSONArray rows=new JSONArray(preferences.getString("discovered_models","[]"));
   for(int i=0;i<rows.length();i++){
    JSONObject x=rows.getJSONObject(i);String sha=x.getString("sha"),id=x.getString("id"),url=x.getString("url");
    long size=x.getLong("size");
    if(id.equals("sha-"+sha)&&Discovery.digest(sha)&&ModelCatalog.allowed(new java.net.URL(url))&&size>=1024*1024&&size<=32L*1024*1024*1024)
     entries.add(new ModelCatalog.Entry(id,x.getString("label"),url,sha,size));
   }
  }catch(Exception ignored){}
 }
 void remember(ModelCatalog.Entry e)throws Exception{
  for(ModelCatalog.Entry old:entries)if(old.id.equals(e.id))return;
  JSONArray arr=new JSONArray(preferences.getString("discovered_models","[]"));
  if(arr.length()>=150)throw new IOException("catalog_limit");
  arr.put(new JSONObject().put("id",e.id).put("label",e.label).put("url",e.url).put("sha",e.sha).put("size",e.size));
  if(!preferences.edit().putString("discovered_models",arr.toString()).commit())throw new IOException("preferences");
  entries.add(e);
 }
 TextView text(String s){TextView t=new TextView(this);t.setText(s);t.setTextSize(16);t.setTextColor(INK);t.setPadding(0,dp(6),0,dp(8));content.addView(t);return t;}
 void caption(String s){TextView t=text(s);t.setTextSize(13);t.setTextColor(MUTED);}
 void title(String s){TextView t=text(s);t.setTextSize(23);t.setTextColor(GOLD);t.setTypeface(null,android.graphics.Typeface.BOLD);}
 Button button(String s,Runnable run){Button b=new Button(this);b.setText(s);b.setAllCaps(false);b.setOnClickListener(v->run.run());content.addView(b);controls.add(b);b.setEnabled(!BUSY.get());return b;}
 EditText input(String hint,String value,int lines){EditText e=new EditText(this);e.setHint(hint);e.setText(value);e.setTextColor(INK);e.setHintTextColor(MUTED);e.setMinLines(lines);content.addView(e);controls.add(e);e.setEnabled(!BUSY.get());return e;}
 Spinner spinner(String[] names){Spinner s=new Spinner(this);ArrayAdapter<String> a=new ArrayAdapter<>(this,android.R.layout.simple_spinner_item,names);a.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);s.setAdapter(a);content.addView(s);controls.add(s);s.setEnabled(!BUSY.get());return s;}
 void toast(String s){if(!gone)Toast.makeText(this,s,Toast.LENGTH_LONG).show();}
 void lock(boolean locked){for(View v:controls)v.setEnabled(!locked);if(pauseButton!=null)pauseButton.setEnabled(locked&&downloading);}
 boolean begin(){if(!BUSY.compareAndSet(false,true)){toast("Другая операция ещё выполняется");return false;}lock(true);return true;}
 void done(Runnable r){BUSY.set(false);runOnUiThread(()->{if(gone)return;lock(false);r.run();});}
 String safeError(Throwable e){
  String m=e.getMessage();return m!=null&&m.matches("[a-z_0-9 ]{1,100}")?m:e.getClass().getSimpleName();
 }
 void fail(Throwable e){String msg=safeError(e);done(()->{if(status!=null)status.setText("Операция не завершена: "+msg);toast("Операция не завершена: "+msg);});}
 void show(int target){
  if(action!=null&&page==3)pendingAction=action.getText().toString();
  page=Math.max(0,Math.min(3,target));preferences.edit().putInt("page",page).apply();
  action=null;status=null;progress=null;pauseButton=null;controls.clear();
  LinearLayout shell=new LinearLayout(this);shell.setOrientation(1);shell.setBackgroundColor(BG);int pad=dp(12);shell.setPadding(pad,pad,pad,pad);
  if(Build.VERSION.SDK_INT>=35)shell.setOnApplyWindowInsetsListener((v,i)->{android.graphics.Insets in=i.getInsets(WindowInsets.Type.systemBars()|WindowInsets.Type.displayCutout());v.setPadding(pad+in.left,pad+in.top,pad+in.right,pad+in.bottom);return i;});
  TextView head=new TextView(this);head.setText("NPR-GM");head.setTextSize(28);head.setTextColor(GOLD);shell.addView(head);
  LinearLayout tabs=new LinearLayout(this);String[] names={"Кампании","Ведущие","Настройки"};
  for(int i=0;i<names.length;i++){final int index=i;Button b=new Button(this);b.setAllCaps(false);b.setText(names[i]);b.setTextSize(12);if(i==page)b.setTextColor(GOLD);b.setOnClickListener(v->show(index));tabs.addView(b,new LinearLayout.LayoutParams(0,-2,1));controls.add(b);}
  if(isModelPicker()){
   Button back=new Button(this);back.setAllCaps(false);back.setText("К кампании");back.setOnClickListener(v->finish());shell.addView(back);
  }else shell.addView(tabs);
  ScrollView scroll=new ScrollView(this);content=new LinearLayout(this);content.setOrientation(1);scroll.addView(content);shell.addView(scroll,new LinearLayout.LayoutParams(-1,0,1));setContentView(shell);
  if(page==0)games();else if(page==1)modelPage();else if(page==2)settings();else storiesPage();
  lock(BUSY.get());
 }
 void games(){
  button("Новая кампания",this::newWorldDialog);
  for(JSONObject item:PortableWorlds.list(this)){
   String id=item.optString("id");
   String name=item.optString("title","Кампания");
   campaignCard(name,item.optString("hero"),()->openLocal(id),()->deleteCampaign(name,EngineChoice.LOCAL,id));
  }
  for(EngineChoice engine:new EngineChoice[]{EngineChoice.SHIKI,EngineChoice.BLEACH}){
   if(engine.installed(this))campaignCard(engine.title,"На устройстве",()->openGame(engine),
     ()->deleteCampaign(engine.title,engine,""));
  }
  button("Восстановить из файла",()->startActivityForResult(new Intent(Intent.ACTION_OPEN_DOCUMENT)
    .setType("application/zip").addCategory(Intent.CATEGORY_OPENABLE),PORTABLE_RESTORE));
  button("Импорт с GitHub",()->new AlertDialog.Builder(this).setTitle("Импорт кампании")
    .setItems(new String[]{EngineChoice.SHIKI.title,EngineChoice.BLEACH.title},(d,i)->openGame(i==0?EngineChoice.SHIKI:EngineChoice.BLEACH))
    .setNegativeButton("Отмена",null).show());
  if(!campaigns.list().isEmpty()) button("Старые локальные истории",()->show(3));
 }
 void campaignCard(String name,String description,Runnable open,Runnable delete){
  LinearLayout card=new LinearLayout(this);
  card.setOrientation(LinearLayout.VERTICAL);
  card.setPadding(dp(16),dp(15),dp(16),dp(12));
  android.graphics.drawable.GradientDrawable surface=new android.graphics.drawable.GradientDrawable();
  surface.setColor(0xff1d262b);surface.setCornerRadius(dp(18));surface.setStroke(dp(1),0xff374247);
  card.setBackground(surface);
  LinearLayout.LayoutParams lp=new LinearLayout.LayoutParams(-1,-2);lp.setMargins(0,dp(8),0,dp(10));content.addView(card,lp);
  TextView heading=new TextView(this);heading.setText(name);heading.setTextSize(23);heading.setTextColor(INK);
  heading.setTypeface(android.graphics.Typeface.create("serif",android.graphics.Typeface.NORMAL));card.addView(heading);
  if(!description.isEmpty()){
   TextView detail=new TextView(this);detail.setTextColor(MUTED);detail.setTextSize(14);detail.setText(description);card.addView(detail);
  }
  LinearLayout actions=new LinearLayout(this);card.addView(actions);
  Button launch=new Button(this);launch.setAllCaps(false);launch.setText("Продолжить");
  launch.setOnClickListener(v->open.run());actions.addView(launch,new LinearLayout.LayoutParams(0,-2,1));controls.add(launch);
  Button options=new Button(this);options.setText("⋮");options.setContentDescription("Меню кампании «"+name+"»");
  actions.addView(options,new LinearLayout.LayoutParams(dp(54),-2));controls.add(options);
  options.setOnClickListener(v->{
   PopupMenu popup=new PopupMenu(this,options);
   popup.getMenu().add("Удалить кампанию").setOnMenuItemClickListener(item->{delete.run();return true;});
   popup.show();
  });
 }

 private void deleteCampaign(String name,EngineChoice kind,String id){
  confirmDeletion(name,()->{
   if(!begin())return;
   worker.execute(()->{
    try{
     boolean cleaned=PortableWorlds.deleteCampaign(this,kind,id);
     done(()->{show(0);toast(cleaned?"Кампания удалена":"Кампания удалена из списка. Очистка продолжится при запуске.");});
    }catch(IOException e){done(()->{show(0);toast("Не удалось удалить кампанию.");});}
   });
  });
 }

 private void confirmDeletion(String name,Runnable delete){
  new AlertDialog.Builder(this).setTitle("Удалить кампанию?")
    .setMessage("«"+name+"». Локальное сохранение и правки этой кампании будут удалены. Удаление окончательное.")
    .setNegativeButton("Отмена",null).setPositiveButton("Удалить",(d,w)->delete.run()).show();
 }
 void openGame(EngineChoice engine){
  Intent intent=new Intent(this,OriginalActivity.class);intent.putExtra("campaign",engine.name());startActivity(intent);
 }
 void openLocal(String id){
  startActivity(new Intent(this,OriginalActivity.class).putExtra("campaign","LOCAL").putExtra("local_id",id));
 }
 EditText campaignField(LinearLayout container,String label,int maximum,int lines){
  TextView caption=new TextView(this);caption.setText(label);caption.setTextSize(13);caption.setTextColor(MUTED);container.addView(caption);
  EditText field=new EditText(this);field.setHint(label);
  field.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_FLAG_CAP_SENTENCES |
    (lines>1?InputType.TYPE_TEXT_FLAG_MULTI_LINE:0));
  field.setFilters(new android.text.InputFilter[]{new android.text.InputFilter.LengthFilter(maximum)});
  field.setMinLines(lines);field.setMaxLines(lines+2);container.addView(field);
  return field;
 }
 void newWorldDialog(){
  ScrollView scroll=new ScrollView(this);LinearLayout fields=new LinearLayout(this);
  fields.setOrientation(LinearLayout.VERTICAL);fields.setPadding(dp(24),dp(10),dp(24),dp(8));scroll.addView(fields);
  EditText name=campaignField(fields,"Название",120,1),hero=campaignField(fields,"Главный герой",120,1);
  EditText place=campaignField(fields,"Место начала (по желанию)",220,1);
  EditText premise=campaignField(fields,"Мир и завязка (по желанию)",6000,3);
  AlertDialog dialog=new AlertDialog.Builder(this).setTitle("Новая кампания").setView(scroll)
    .setNegativeButton("Отмена",null).setPositiveButton("Создать",null).create();
  dialog.setOnShowListener(d->dialog.getButton(AlertDialog.BUTTON_POSITIVE).setOnClickListener(v->{
   String title=name.getText().toString().trim(), actor=hero.getText().toString().trim();
   if(title.isEmpty()){name.setError("Введи название");return;}
   if(actor.isEmpty()){hero.setError("Введи имя героя");return;}
   String location=place.getText().toString(),start=premise.getText().toString();
   if(!begin())return;
   dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(false);
   dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(false);
   dialog.setCancelable(false);
   worker.execute(()->{
    try{
     File bundle=PortableWorlds.engineAsset(this);
     String id=PortableWorlds.call(this,"create",getNoBackupFilesDir().getAbsolutePath(),bundle.getAbsolutePath(),
       title,actor,location,start).getString("id");
     done(()->{dialog.dismiss();show(0);openLocal(id);});
    }catch(Exception|LinkageError e){
     String error=PortableWorlds.error(e);
     done(()->{
      dialog.setCancelable(true);
      dialog.getButton(AlertDialog.BUTTON_POSITIVE).setEnabled(true);
      dialog.getButton(AlertDialog.BUTTON_NEGATIVE).setEnabled(true);
      premise.setError(error);
      toast(error);
     });
    }
   });
  }));
  dialog.show();
 }
 void restoreLocal(Uri uri){
  if(!begin())return;
  worker.execute(()->{
   File file=new File(getCacheDir(),"campaign-"+UUID.randomUUID()+".zip");
   try{
    PortableWorlds.copyDocument(this,uri,file,4L*1024*1024*1024);
    String format=PortableWorlds.module(this,"mobile_storage").callAttr("backup_metadata",file.getAbsolutePath()).get("format").toString();
    if(format.equals("npr-mobile-local/1")){
     String id=PortableWorlds.call(this,"import_state",getNoBackupFilesDir().getAbsolutePath(),
       PortableWorlds.engineAsset(this).getAbsolutePath(),file.getAbsolutePath()).getString("id");
     done(()->{show(0);openLocal(id);});
    }else{
     EngineChoice choice=format.startsWith("bleach-")?EngineChoice.BLEACH:EngineChoice.SHIKI;
     done(()->startActivity(new Intent(this,OriginalActivity.class).setData(uri)
       .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION).putExtra("campaign",choice.name())));
    }
   }catch(Exception|LinkageError e){fail(e);}
   finally{file.delete();}
  });
 }
 void storiesPage(){
  title("Локальные истории");button("К кампаниям",()->show(0));
  List<JSONObject> all=campaigns.list();
  if(!all.isEmpty()){
   String[] names=new String[all.size()];int selected=0;
   for(int i=0;i<all.size();i++){JSONObject c=all.get(i);names[i]=c.optString("title")+" · "+c.optJSONArray("turns").length()+" ходов";if(c.optString("id").equals(activeId))selected=i;}
   String picked=all.get(selected).optString("id");if(activeId.isEmpty()||!activeId.equals(picked)&&all.stream().noneMatch(c->c.optString("id").equals(activeId)))activate(picked);
   Spinner s=spinner(names);s.setSelection(selected);
   s.setOnItemSelectedListener(new android.widget.AdapterView.OnItemSelectedListener(){
    public void onNothingSelected(android.widget.AdapterView<?> a){}
    public void onItemSelected(android.widget.AdapterView<?> a,View v,int pos,long id){
     String key=all.get(pos).optString("id");
     if(!key.equals(activeId)&&!BUSY.get()){
      if(!draftGm.isEmpty()){toast("Сначала прими или отклони черновик");return;}
      activate(key);pendingAction="";action=null;show(3);
     }
    }
   });
  }else caption("Пока нет локальных кампаний.");
  button("Новая игра",()->createDialog(false));
  button("Восстановить резервную копию",()->{
   if(!draftGm.isEmpty()){toast("Сначала прими или отклони черновик");return;}
   Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT);i.setType("application/zip");i.addCategory(Intent.CATEGORY_OPENABLE);startActivityForResult(i,RESTORE);
  });
  if(activeId.isEmpty())return;
  try{
   JSONObject c=campaigns.load(activeId);JSONArray rows=c.getJSONArray("turns");String kind=c.getString("kind");
   title(c.getString("title"));if(kind.equals("shiki"))caption("Локальная ветвь от "+c.getString("cursor")+" • не каноническая запись NPR");
   caption("Сохранено ходов: "+rows.length()+" · Ведущий: "+GmModel.label(this,preferences));
   if(rows.length()==0)text(c.getString("initial").isEmpty()?c.getString("seed"):c.getString("initial"));
   else{JSONObject last=rows.getJSONObject(rows.length()-1);caption("Последняя заявка: "+last.getString("player"));text(last.getString("gm"));}
   button("Хроника",()->history(activeId));button("Память / поправки игрока",()->editNotes(activeId));
   button("Поиск по истории",()->recallDialog(activeId));
   button("Резервная копия кампании",()->{exportId=activeId;Intent i=new Intent(Intent.ACTION_CREATE_DOCUMENT);i.setType("application/zip");i.addCategory(Intent.CATEGORY_OPENABLE);i.putExtra(Intent.EXTRA_TITLE,"NPR-"+activeId+".zip");startActivityForResult(i,EXPORT);});
   String id=activeId;
   button("Удалить кампанию",()->confirmDeletion(c.optString("title"),()->{
    if(!begin())return;
    worker.execute(()->{
     try{
      campaigns.delete(id);
      done(()->{if(draftId.equals(id))clearDraft();activate("");action=null;pendingAction="";show(0);toast("Кампания удалена");});
     }catch(Exception e){fail(e);}
    });
   }));
   if(!draftGm.isEmpty()&&draftId.equals(activeId)){
    title("Черновик хода");caption(draftPlayer);text(draftGm);
    button("Принять и сохранить ход",this::accept);
    button("Отклонить черновик",()->{pendingAction=draftPlayer;clearDraft();show(3);});
   }else{
    title("Твоя заявка");action=input("Что делает или говорит персонаж?",pendingAction,3);
    status=text("");button("Продолжить игру",()->generateTurn(activeId,action.getText().toString()));
   }
  }catch(Exception e){caption("Кампания недоступна: "+safeError(e));}
 }
 void activate(String key){activeId=key;preferences.edit().putString("campaign",key).apply();}
 void createDialog(boolean shiki){
  if(!draftGm.isEmpty()){toast("Сначала прими или отклони черновик");return;}
  if(shiki)try{Snapshot.current(root);}catch(Exception e){toast("Сначала подключи GitHub и импортируй NPR");return;}
  LinearLayout l=new LinearLayout(this);l.setOrientation(1);l.setPadding(dp(20),0,dp(20),0);
  EditText name=new EditText(this);name.setSingleLine(true);name.setHint("Название кампании");if(shiki)name.setText("Мугами Шики — локальная ветвь");l.addView(name);
  EditText seed=new EditText(this);seed.setHint("Мир, персонаж, правила, начальная ситуация");seed.setMinLines(4);if(!shiki)l.addView(seed);
  new AlertDialog.Builder(this).setTitle(shiki?"Продолжить локально":"Новая кампания").setMessage(shiki?"Снимок и исходная история сохранятся. Новые ходы будут храниться только в этой литературной ветви.":"Опиши мир и героя. Ты можешь задать любые правила, но их соблюдение моделью не гарантировано.")
   .setView(l).setNegativeButton("Отмена",null).setPositiveButton("Создать",(d,w)->{
    try{JSONObject c=campaigns.create(name.getText().toString().trim(),seed.getText().toString().trim(),shiki);activate(c.getString("id"));pendingAction="";action=null;show(3);}
    catch(Exception e){toast("Кампания не создана: "+safeError(e));}
   }).show();
 }
 void editNotes(String id){
  try{JSONObject c=campaigns.load(id);EditText e=new EditText(this);e.setMinLines(5);e.setText(c.getString("notes"));
   new AlertDialog.Builder(this).setTitle("Постоянные поправки и факты").setMessage("Эти сведения получает ведущий при каждом ходе.").setView(e).setNegativeButton("Отмена",null)
    .setPositiveButton("Сохранить",(d,w)->{if(!draftGm.isEmpty()){toast("Отклони черновик перед изменением памяти");return;}try{campaigns.notes(id,e.getText().toString());toast("Память сохранена");}catch(Exception ex){toast(safeError(ex));}}).show();
  }catch(Exception e){toast(safeError(e));}
 }
 void history(String id){
  try{JSONObject c=campaigns.load(id);JSONArray rows=c.getJSONArray("turns");
   StringBuilder b=new StringBuilder();if(rows.length()>30)b.append("Последние 30 ходов из ").append(rows.length()).append(". Полный журнал в резервной копии.\n\n");
   else b.append(c.getString("initial")).append("\n\n");
   for(int i=Math.max(0,rows.length()-30);i<rows.length();i++){JSONObject t=rows.getJSONObject(i);b.append("Ход ").append(i+1).append("\nИгрок: ").append(t.getString("player")).append("\nВедущий: ").append(t.getString("gm")).append("\n\n");}
   new AlertDialog.Builder(this).setTitle("Хроника локальной ветви").setMessage(b.toString()).setPositiveButton("Закрыть",null).show();
  }catch(Exception e){toast(safeError(e));}
 }
 void recallDialog(String id){
  EditText q=new EditText(this);q.setHint("Имя, место, предмет");
  new AlertDialog.Builder(this).setTitle("Поиск по сыгранному").setView(q).setNegativeButton("Отмена",null).setPositiveButton("Найти",(d,w)->{
   String v=q.getText().toString();if(!begin())return;
   worker.execute(()->{try{String r=campaigns.recall(campaigns.load(id),v);done(()->new AlertDialog.Builder(this).setTitle("Архивные совпадения").setMessage(r.isEmpty()?"Совпадений нет":r).setPositiveButton("Закрыть",null).show());}catch(Exception e){fail(e);}});
  }).show();
 }
 void clearDraft(){draftGm="";draftId="";draftPlayer="";draftSeq=-1;}
 void accept(){
  try{campaigns.append(draftId,draftSeq,draftPlayer,draftGm);clearDraft();pendingAction="";action=null;show(3);}
  catch(Exception e){toast("Ход не сохранён: "+safeError(e));}
 }
 static String sanitizeReply(String s)throws IOException{
  String out=s.trim();int p=out.lastIndexOf("</think>");if(p>=0)out=out.substring(p+8).trim();
  if(out.isEmpty()||out.contains("<think>")||out.contains("<|")||out.indexOf('\ufffd')>=0)throw new IOException("incomplete_output");
  return out;
 }
 int window(){return preferences.getInt("window",8192);}
 int threads(){return preferences.getInt("threads",4);}
 int limit(){return preferences.getInt("limit",512);}
 float temp(){return preferences.getFloat("temperature",0.7f);}
 String selectedModel(){return GmModel.selected(this,preferences);}
 String generate(String uri,String system,String user)throws Exception{
  LocalQwen.load();
  int[] cpu=LocalQwen.threads(this,threads());
  try(AssetFileDescriptor model=GmModel.open(this,uri)){
   byte[] out=LocalQwen.generateChat(model.getParcelFileDescriptor().getFd(),model.getStartOffset(),model.getDeclaredLength(),
     Campaign.clean(system).getBytes(StandardCharsets.UTF_8),Campaign.clean(user).getBytes(StandardCharsets.UTF_8),
     limit(),window(),cpu[0],cpu[1],temp());
   if(out==null)throw new IOException("native_empty");
   return sanitizeReply(new String(out,StandardCharsets.UTF_8));
  }
 }
 void generateTurn(String id,String player){
  if(selectedModel().isEmpty()){toast("Установи или выбери модель");return;}
  if(player.trim().isEmpty()||player.length()>8000){toast("Введи заявку до 8000 знаков");return;}
  if(!draftGm.isEmpty()||!begin())return;
  String uri=selectedModel();status.setText("Поиск контекста и локальная генерация. Ход ещё не записан.");
  worker.execute(()->{
   try{JSONObject c=campaigns.load(id);int n=c.getJSONArray("turns").length();
    String user=campaigns.context(c,player);
    String gm=generate(uri,Campaign.RULES,user);
    done(()->{draftId=id;draftSeq=n;draftPlayer=player;draftGm=gm;action=null;pendingAction="";show(3);});
   }catch(Throwable e){fail(e);}
  });
 }
 void modelPage(){
  title("Ведущие");caption("Выбранный ведущий работает на телефоне. Модель памяти устанавливается отдельно в кампании.");
  String label=GmModel.label(this,preferences);
  text(label.isEmpty()?"Выбери ведущего":"Выбран · "+label);
  String builtIn=GmModel.builtInName(this);
  if(!builtIn.isEmpty()&&!GmModel.BUILT_IN.equals(selectedModel()))
   button("Выбрать встроенного ведущего",()->selectModel(GmModel.BUILT_IN,builtIn));
  button("Найти на Hugging Face",()->searchDialog(false));button("Найти на GitHub",()->searchDialog(true));button("Импортировать GGUF с устройства",this::pick);
  String[] names=new String[entries.size()];for(int i=0;i<entries.size();i++){ModelCatalog.Entry e=entries.get(i);names[i]=e.label+(ModelCatalog.installed(modelRoot,e).exists()?" · на диске":ModelCatalog.partial(modelRoot,e).exists()?" · частично":"");}
  models=spinner(names);
  String current=selectedModel();
  for(int i=0;i<entries.size();i++) if(current.equals(Uri.fromFile(ModelCatalog.installed(modelRoot,entries.get(i))).toString())) {
   models.setSelection(i);break;
  }
  status=text("");progress=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);progress.setMax(1000);content.addView(progress);
  button("Скачать / выбрать установленную",()->download(entries.get(models.getSelectedItemPosition())));
  pauseButton=button("Приостановить",()->{pause=true;if(status!=null)status.setText("Остановка после текущего блока…");});pauseButton.setEnabled(false);
  button("Удалить выбранные файлы",()->removeModel(entries.get(models.getSelectedItemPosition())));
  EditText q=input("Тест модели","Кратко опиши заснеженную горную тропу.",2);button("Проверить генерацию",()->probe(q.getText().toString()));
 }
 void searchDialog(boolean gh){
  EditText q=new EditText(this);q.setText("Qwen3.5");q.setHint("Название модели или owner/repo");
  new AlertDialog.Builder(this).setTitle(gh?"GitHub: репозитории и Releases":"Hugging Face: GGUF").setView(q).setNegativeButton("Отмена",null).setPositiveButton("Найти",(d,w)->{
   String query=q.getText().toString().trim();if(!begin())return;
   status.setText("Поиск…");worker.execute(()->{
    try{if(Discovery.repoId(query)){List<ModelCatalog.Entry> f=Discovery.files(query,gh);done(()->showFiles(f));}
     else{List<String> r=Discovery.search(query,gh);done(()->{
       if(r.isEmpty()){status.setText("Репозитории не найдены");return;}
       new AlertDialog.Builder(this).setTitle("Репозитории").setItems(r.toArray(new String[0]),(x,pos)->fetchFiles(r.get(pos),gh)).setNegativeButton("Закрыть",null).show();
      });}
    }catch(Exception e){fail(e);}
   });
  }).show();
 }
 void fetchFiles(String id,boolean gh){if(!begin())return;status.setText("Получение файлов…");worker.execute(()->{try{List<ModelCatalog.Entry> r=Discovery.files(id,gh);done(()->showFiles(r));}catch(Exception e){fail(e);}});}
 void showFiles(List<ModelCatalog.Entry> r){
  if(r.isEmpty()){status.setText("Не найдено одиночных GGUF с размером и SHA-256. Попробуй Hugging Face.");return;}
  String[] names=new String[r.size()];for(int i=0;i<names.length;i++)names[i]=r.get(i).label;
  new AlertDialog.Builder(this).setTitle("Доступные файлы").setItems(names,(d,i)->{try{remember(r.get(i));show(1);download(r.get(i));}catch(Exception e){toast(safeError(e));}}).setNegativeButton("Закрыть",null).show();
 }
 void download(ModelCatalog.Entry e){
  if(ModelCatalog.installed(modelRoot,e).length()==e.size){startDownload(e);return;}
  new AlertDialog.Builder(this).setTitle("Установить модель?").setMessage(e.label+"\nСкачивание нескольких гигабайт может расходовать мобильный трафик. Рекомендуется Wi-Fi. Совместимость и условия лицензии проверяй перед использованием.")
   .setNegativeButton("Отмена",null).setPositiveButton("Установить",(d,w)->startDownload(e)).show();
 }
 void startDownload(ModelCatalog.Entry e){
  if(!begin())return;pause=false;downloading=true;lock(true);status.setText("Подготовка "+e.label);
  worker.execute(()->{
   try{File f=ModelCatalog.acquire(modelRoot,e,()->pause||gone,bytes->runOnUiThread(()->{if(!gone&&progress!=null){progress.setProgress((int)(bytes*1000/e.size));status.setText(bytes==e.size?"Проверка SHA-256…":String.format(Locale.ROOT,"%.2f / %.2f ГБ",bytes/1e9,e.size/1e9));}}));
    done(()->{downloading=false;selectModel(Uri.fromFile(f).toString(),e.label);});
   }catch(Exception e1){String msg=safeError(e1);done(()->{downloading=false;lock(false);status.setText("Загрузка не завершена: "+msg+". Частичный файл сохранён, если доступен.");});}
  });
 }
 void removeModel(ModelCatalog.Entry e){
  new AlertDialog.Builder(this).setTitle("Удалить файлы модели?").setMessage(e.label+"\nИстория кампаний не затрагивается.")
   .setNegativeButton("Отмена",null).setPositiveButton("Удалить",(d,w)->{
    if(BUSY.get())return;File f=ModelCatalog.installed(modelRoot,e),p=ModelCatalog.partial(modelRoot,e);
    boolean ok=(!f.exists()||f.delete())&(!p.exists()||p.delete());
    if(!f.exists()&&Uri.fromFile(f).toString().equals(selectedModel())){
     preferences.edit().remove("uri").remove("name").apply();LocalQwen.releaseInBackground();
    }
    show(1);toast(ok?"Файлы удалены":"Удалены не все файлы");
   }).show();
 }
 void pick(){Intent i=new Intent(Intent.ACTION_OPEN_DOCUMENT);i.setType("*/*");i.addCategory(Intent.CATEGORY_OPENABLE);i.putExtra(Intent.EXTRA_LOCAL_ONLY,true);i.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION|Intent.FLAG_GRANT_PERSISTABLE_URI_PERMISSION);startActivityForResult(i,PICK);}

 private boolean isModelPicker(){return getIntent().getBooleanExtra(PICK_GM,false);}

 private void selectModel(String uri,String name){
  preferences.edit().putString("uri",uri).putString("name",name).apply();
  if(isModelPicker()){setResult(RESULT_OK);finish();}
  else{show(1);toast("Ведущий выбран");}
 }
 void probe(String q){
  if(selectedModel().isEmpty()||q.trim().isEmpty()||q.length()>4000){toast("Выбери модель и тестовый запрос");return;}
  if(!begin())return;String uri=selectedModel();status.setText("Локальная генерация…");
  worker.execute(()->{try{String out=generate(uri,"Отвечай на русском языке.",q);done(()->status.setText(out));}catch(Throwable e){fail(e);}});
 }
 @Override protected void onActivityResult(int request,int result,Intent data){
  super.onActivityResult(request,result,data);if(result!=RESULT_OK||data==null||data.getData()==null)return;Uri uri=data.getData();
  if(request==PORTABLE_RESTORE){restoreLocal(uri);return;}
  if(request==EXPORT){String key=exportId;if(key.isEmpty()||!begin())return;
   worker.execute(()->{try(OutputStream out=getContentResolver().openOutputStream(uri,"w")){if(out==null)throw new IOException("backup_open");campaigns.exportZip(key,out);done(()->toast("Резервная копия записана"));}catch(Exception e){fail(e);}});return;
  }
  if(request==RESTORE){if(!draftGm.isEmpty()||!begin())return;
   worker.execute(()->{try(InputStream in=getContentResolver().openInputStream(uri)){if(in==null)throw new IOException("backup_open");String key=campaigns.importZip(in).getString("id");done(()->{activate(key);action=null;pendingAction="";show(3);toast("Кампания восстановлена отдельной копией");});}catch(Exception e){fail(e);}});return;
  }
  if(request!=PICK)return;String name=null;
  try(Cursor c=getContentResolver().query(uri,new String[]{OpenableColumns.DISPLAY_NAME},null,null,null)){if(c!=null&&c.moveToFirst())name=c.getString(0);}catch(Exception ignored){}
  if(name==null||!name.toLowerCase(Locale.ROOT).endsWith(".gguf")){toast("Выбери GGUF");return;}
  try{getContentResolver().takePersistableUriPermission(uri,Intent.FLAG_GRANT_READ_URI_PERMISSION);
   selectModel(uri.toString(),name);}catch(Exception e){toast("Нет постоянного доступа к файлу");}
 }
 void settings(){
  title("Локальная генерация");
  if(LocalQwen.pixelProfile()) caption("Профиль Pixel 10 Pro включён. При нагреве или экономии заряда приложение снижает нагрузку.");
  text("Контекст");int[] windows={2048,4096,8192};Spinner w=spinner(new String[]{"2048","4096","8192"});w.setSelection(window()==2048?0:window()==4096?1:2);
  text("Потоки CPU");int[] counts={2,4,6,8};Spinner t=spinner(new String[]{"2","4","6","8"});t.setSelection(threads()==2?0:threads()==6?2:threads()==8?3:1);
  text("Максимум токенов ответа");int[] limits={256,384,512,768};Spinner l=spinner(new String[]{"256","384","512","768"});l.setSelection(limit()==256?0:limit()==384?1:limit()==768?3:2);
  text("Температура");float[] temps={0f,0.3f,0.7f,1f};Spinner s=spinner(new String[]{"0","0,3","0,7","1,0"});s.setSelection(temp()==0?0:temp()==0.3f?1:temp()==1?3:2);
  button("Сохранить настройки",()->{preferences.edit().putInt("window",windows[w.getSelectedItemPosition()]).putInt("threads",counts[t.getSelectedItemPosition()]).putInt("limit",limits[l.getSelectedItemPosition()]).putFloat("temperature",temps[s.getSelectedItemPosition()]).apply();toast("Настройки сохранены");});
  title("Хранение");caption("Резервная копия и управление памятью доступны в меню кампании.");
 }
 @Override public void onDestroy(){gone=true;pause=true;worker.shutdown();super.onDestroy();}
}
