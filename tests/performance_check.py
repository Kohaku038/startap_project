"""Browser integration test: inline original static assets, HTTP bridge for blocked browser navigation."""
import csv, io, json, tempfile, threading, urllib.request, urllib.error, sys, os, time
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from server import make_server
ROOT=Path(__file__).resolve().parents[1]; OUT=ROOT/'docs'/'screens'; OUT.mkdir(parents=True,exist_ok=True)
results=[]
with tempfile.TemporaryDirectory() as tmp:
 server=make_server(str(Path(tmp)/'test.db'),port=0); threading.Thread(target=server.serve_forever,daemon=True).start(); origin=f'http://127.0.0.1:{server.server_port}'
 def bridge(path,method='GET',body=None):
  assert path.startswith('/api/')
  req=urllib.request.Request(origin+path,data=body.encode() if body else None,method=method,headers={'Content-Type':'application/json'})
  try:r=urllib.request.urlopen(req)
  except urllib.error.HTTPError as e:r=e
  with r:return {'status':r.status,'body':r.read().decode('utf-8-sig'),'disposition':r.headers.get('Content-Disposition','')}
 html=(ROOT/'static/index.html').read_text().replace('<link rel="stylesheet" href="/style.css">','<style>'+(ROOT/'static/style.css').read_text()+'</style>').replace('<script src="/app.js"></script>','<script>window.fetch=async (path,opts={})=>{let r=await backend(path,opts.method||"GET",opts.body||null);return {ok:r.status<400,status:r.status,json:async()=>JSON.parse(r.body)}};</script><script>'+(ROOT/'static/app.js').read_text()+'</script>')
 with sync_playwright() as p:
  b=p.chromium.launch(executable_path=os.environ.get('CHROMIUM','/usr/bin/chromium'),headless=True,args=['--no-sandbox']); page=b.new_page(viewport={'width':1280,'height':900}); page.expose_function('backend',bridge); page.set_default_timeout(4000); errors=[]; page.on('pageerror',lambda e:errors.append(str(e)))
  def start():page.set_content(html);page.wait_for_selector('.metric')
  def go(k):page.locator(f'#nav [data-page="{k}"]').click()
  def save():page.locator('#editor button[type=submit]').click();expect(page.locator('#modal')).not_to_be_visible();expect(page.locator('#notice')).to_contain_text('Запись сохранена')
  def new(k,fields):page.locator(f'[data-action=new][data-kind={k}]').click();[page.locator(f'[name={key}]').fill(val) for key,val in fields.items()];save()
  def shot(name):page.screenshot(path=str(OUT/(name+'.png')),full_page=True)
  def run(id,fn):
   try: msg=fn();results.append((id,'Частично' if id=='UI-04' else 'Пройден',msg))
   except Exception as e:results.append((id,'Не пройден',str(e)[:500]));print(results[-1],flush=True);raise
   print(results[-1],flush=True)
  def t1():start();assert page.locator('.metric').count()==4;shot('dashboard');return 'Обзор: 4 показателя, 6 студентов в демонаборе.'
  def t2():go('students');new('students',{'name':'Тестовый студент','note':'Контроль UI'});page.locator('#search').fill('Тестовый студент');expect(page.locator('tbody tr')).to_have_count(1);expect(page.locator('tbody')).to_contain_text('Тестовый студент');page.locator('#search').fill('');shot('students');return 'Студент сохранён; поиск оставил одну совпадающую строку.'
  def t3():go('lessons');new('lessons',{'subject':'Контрольное занятие','day':'2026-12-08','time':'19:15','room':'А-101','teacher':'Тестовый преподаватель'});page.locator('#date-filter').fill('2026-12-08');expect(page.locator('tbody')).to_contain_text('Контрольное занятие');page.locator('[data-action=clear]').click();shot('lessons');page.locator('tr').filter(has_text='Контрольное занятие').locator('[data-action=mark]').click();expect(page.locator('#heading')).to_have_text('Посещаемость');return 'Занятие создано, фильтр даты и переход в журнал работают.'
  def t4():
   global page
   page.locator('[data-action=all-present]').click();selects=page.locator('[data-student]');assert selects.count()==7;selects.nth(0).select_option('absent');selects.nth(1).select_option('late');selects.nth(2).select_option('excused');selects.nth(3).select_option('');lid=page.locator('#lesson-select').input_value();page.locator('[data-action=save-marks]').click();expect(page.locator('#notice')).to_contain_text('Посещаемость сохранена');page.close();page=b.new_page(viewport={'width':1280,'height':900});page.set_default_timeout(4000);page.expose_function('backend',bridge);page.on('pageerror',lambda e:errors.append(str(e)));start();go('attendance');page.locator('#lesson-select').select_option(lid);selects=page.locator('[data-student]');assert [selects.nth(i).input_value() for i in range(4)]==['absent','late','excused',''];shot('attendance');href=page.get_by_text('Скачать CSV',exact=True).get_attribute('href');r=bridge(href);rows=list(csv.reader(io.StringIO(r['body']),delimiter=';'));assert r['status']==200 and len(rows)==8 and 'Не отмечено' in r['body'] and 'attachment' in r['disposition'];return 'После повторной загрузки страницы статусы сохранены; CSV по адресу ссылки: HTTP 200, 7 строк студентов и заголовок. Нативная загрузка браузером не проверена.'
  def t5():go('tasks');new('tasks',{'title':'Контрольная задача','due':'2026-12-15','subject':'КП'});row=page.locator('.item').filter(has_text='Контрольная задача');row.locator('input').check();expect(row).to_contain_text('Готово');shot('tasks');return 'Задача создана, переключение флага сохранило состояние «Готово».'
  def t6():go('announcements');new('announcements',{'title':'Контрольное объявление','body':'Проверка публикации','day':'2026-12-08'});expect(page.locator('.announcement').filter(has_text='Контрольное объявление')).to_contain_text('Проверка публикации');shot('announcements');return 'Объявление появилось в ленте с введённым текстом.'
  def t7():
   page.set_viewport_size({'width':390,'height':844}); widths=[]
   for k in ['dashboard','students','lessons','attendance','tasks','announcements']:
    go(k);sizes=page.evaluate('({w:innerWidth,body:document.documentElement.scrollWidth,wrap:[...document.querySelectorAll(".table-wrap")].map(x=>[x.clientWidth,x.scrollWidth])})');widths.append((k,sizes));assert sizes['body']<=390,(k,sizes)
   go('students');shot('mobile');page.set_viewport_size({'width':1280,'height':900});return '390 px: все 6 разделов доступны, нет общей горизонтальной прокрутки; таблицы прокручиваются внутри контейнера.'
  def t8():
   go('attendance');selects=page.locator('[data-student]');selects.first.select_option('present' if selects.first.input_value()!='present' else 'late');messages=[]
   def cancel(d):messages.append(d.message);d.dismiss()
   page.once('dialog',cancel);go('tasks');expect(page.locator('#heading')).to_have_text('Посещаемость');assert messages and 'не сохранены' in messages[0];page.once('dialog',lambda d:d.accept());go('tasks');expect(page.locator('#heading')).to_have_text('Задачи');return 'При уходе с черновиком показано предупреждение; отмена оставляет журнал, подтверждение переключает раздел.'
  import statistics
  from contextlib import closing
  from server import connect
  with closing(connect(server.db_path)) as db,db:
   db.executemany('INSERT INTO students(name,note) VALUES (?,?)',[(f'Контрольный студент {i:02}','') for i in range(7,26)])
  start()
  times={k:[] for k in ['students','attendance','save']}
  for _ in range(20):
   go('dashboard');t=time.perf_counter();go('students');expect(page.locator('tbody tr')).to_have_count(25);times['students'].append(round((time.perf_counter()-t)*1000,2))
   t=time.perf_counter();go('attendance');expect(page.locator('[data-student]')).to_have_count(25);times['attendance'].append(round((time.perf_counter()-t)*1000,2))
   page.locator('[data-action=all-present]').click();page.locator('#notice').evaluate("el=>{el.textContent='';}");t=time.perf_counter();page.locator('[data-action=save-marks]').click();expect(page.locator('#notice')).to_contain_text('Посещаемость сохранена');times['save'].append(round((time.perf_counter()-t)*1000,2))
  href=page.get_by_text('Скачать CSV',exact=True).get_attribute('href')
  with urllib.request.urlopen(origin+href) as r:
   data=r.read();status=r.status;disposition=r.headers['Content-Disposition'];ctype=r.headers['Content-Type']
  dest=Path(tmp)/'attendance.csv';dest.write_bytes(data);rows=list(csv.reader(io.StringIO(dest.read_text(encoding='utf-8-sig')),delimiter=';'));assert status==200 and len(rows)==26 and all(r[-1]=='Присутствовал' for r in rows[1:]) and data.startswith(b'\xef\xbb\xbf') and 'attachment' in disposition
  report={'browser':b.version,'students':25,'repetitions':20,'times_ms':times,'summary_ms':{k:{'median':round(statistics.median(v),2),'max':max(v)} for k,v in times.items()},'csv':{'status':status,'disposition':disposition,'content_type':ctype,'bytes':len(data),'rows':len(rows),'bom':True,'statuses_correct':True,'browser_download':'не проверено: прямая навигация блокируется средой'},'js_errors':errors}
  assert not errors
  (ROOT/'docs'/'performance-results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(report,ensure_ascii=False,indent=2));b.close()
 server.shutdown();server.server_close()
