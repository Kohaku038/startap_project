"""Local single-user MVP. Python 3.10+, no external dependencies."""
import argparse, csv, io, json, sqlite3, re
from datetime import date, timedelta
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit, parse_qs
from contextlib import closing

ROOT = Path(__file__).resolve().parent
SCHEMA = '''
CREATE TABLE IF NOT EXISTS students(id INTEGER PRIMARY KEY, name TEXT NOT NULL, note TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS lessons(id INTEGER PRIMARY KEY, day TEXT NOT NULL, time TEXT NOT NULL, subject TEXT NOT NULL, room TEXT NOT NULL DEFAULT '', teacher TEXT NOT NULL DEFAULT '', UNIQUE(day,time));
CREATE TABLE IF NOT EXISTS attendance(lesson_id INTEGER REFERENCES lessons(id) ON DELETE CASCADE, student_id INTEGER REFERENCES students(id) ON DELETE CASCADE, status TEXT NOT NULL CHECK(status IN ('present','absent','late','excused')), PRIMARY KEY(lesson_id,student_id));
CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY, title TEXT NOT NULL, due TEXT NOT NULL, subject TEXT NOT NULL DEFAULT '', done INTEGER NOT NULL DEFAULT 0 CHECK(done IN (0,1)));
CREATE TABLE IF NOT EXISTS announcements(id INTEGER PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL, day TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
'''
KINDS = {'students':('name','note'), 'lessons':('day','time','subject','room','teacher'), 'tasks':('title','due','subject','done'), 'announcements':('title','body','day')}
STATUS = {'present':'Присутствовал','absent':'Отсутствовал','late':'Опоздал','excused':'Уважительная причина'}

def connect(path):
    db=sqlite3.connect(path); db.row_factory=sqlite3.Row; db.execute('PRAGMA foreign_keys=ON'); return db

def initialize(path, demo=True):
    with closing(connect(path)) as db, db:
        db.executescript(SCHEMA)
        if db.execute("SELECT 1 FROM meta WHERE key='initialized'").fetchone(): return
        if demo:
            day=date.today().isoformat(); tomorrow=(date.today()+timedelta(days=1)).isoformat()
            db.executemany('INSERT INTO students(name,note) VALUES (?,?)',[(x,'') for x in ['Александров Алексей','Борисова Анна','Волков Максим','Громова Мария','Денисов Илья','Егорова София']])
            db.executemany('INSERT INTO lessons(day,time,subject,room,teacher) VALUES (?,?,?,?,?)',[(day,'09:00','Базы данных','А-302',''),(day,'10:40','Веб-разработка','А-405',''),(tomorrow,'12:20','Математика','Б-214','')])
            db.executemany('INSERT INTO attendance VALUES (1,?,?)',[(i,s) for i,s in enumerate(['present','present','late','present','absent','excused'],1)])
            db.executemany('INSERT INTO tasks(title,due,subject,done) VALUES (?,?,?,?)',[('Сдать лабораторную работу',tomorrow,'Базы данных',0),('Согласовать список на практику',day,'Организация',0),('Проверить расписание',day,'Организация',1)])
            db.executemany('INSERT INTO announcements(title,body,day) VALUES (?,?,?)',[('Изменение аудитории','Проверьте расписание перед началом занятий.',day),('Сбор вопросов к куратору','Подготовьте вопросы к следующей встрече группы.',day)])
        db.execute("INSERT INTO meta VALUES ('initialized','1')")

def text(d,k,required=False,limit=200):
    v=d.get(k,'');
    if not isinstance(v,str): raise ValueError('Некорректное поле: '+k)
    v=v.strip()
    if (required and not v) or len(v)>limit: raise ValueError('Проверьте поле: '+k)
    return v

def day(d,k):
    v=text(d,k,True,10)
    if date.fromisoformat(v).isoformat()!=v: raise ValueError('Дата должна быть в формате ГГГГ-ММ-ДД')
    return v

def ident(v):
    if type(v) is not int or v<1: raise ValueError('Некорректный идентификатор')
    return v

def values(kind,d):
    if kind=='students': return (text(d,'name',True,120),text(d,'note',False,250))
    if kind=='lessons':
        t=text(d,'time',True,5)
        if not re.fullmatch(r'(?:[01]\d|2[0-3]):[0-5]\d',t): raise ValueError('Некорректное время')
        return (day(d,'day'),t,text(d,'subject',True,120),text(d,'room',False,60),text(d,'teacher',False,120))
    if kind=='tasks':
        done=d.get('done',0)
        if type(done) not in (bool,int) or done not in (0,1): raise ValueError('Некорректный статус')
        return (text(d,'title',True,160),day(d,'due'),text(d,'subject',False,120),int(done))
    return (text(d,'title',True,160),text(d,'body',True,2000),day(d,'day'))

def snapshot(db):
    orders={'students':'name,id','lessons':'day,time,id','tasks':'done,due,id','announcements':'day DESC,id DESC','attendance':'lesson_id,student_id'}
    return {k:[dict(r) for r in db.execute(f'SELECT * FROM {k} ORDER BY {o}')] for k,o in orders.items()}

def save(db,kind,d):
    cols=KINDS[kind]; vals=values(kind,d)
    if 'id' in d:
        i=ident(d['id']); cur=db.execute(f"UPDATE {kind} SET "+','.join(c+'=?' for c in cols)+' WHERE id=?',(*vals,i))
        if not cur.rowcount: raise LookupError('Запись не найдена')
    else:
        cur=db.execute(f"INSERT INTO {kind} ({','.join(cols)}) VALUES ({','.join('?' for c in cols)})",vals); i=cur.lastrowid
    return i

def attendance(db,d):
    lid=ident(d.get('lesson_id')); marks=d.get('marks')
    if not isinstance(marks,list): raise ValueError('Ожидается список отметок')
    if not db.execute('SELECT 1 FROM lessons WHERE id=?',(lid,)).fetchone(): raise LookupError('Занятие не найдено')
    roster={r[0] for r in db.execute('SELECT id FROM students')}; seen=set()
    for m in marks:
        if not isinstance(m,dict): raise ValueError('Некорректная отметка')
        sid=ident(m.get('student_id')); s=m.get('status')
        if sid not in roster or sid in seen or s not in (*STATUS,''): raise ValueError('Некорректная отметка')
        seen.add(sid)
    for m in marks:
        if m['status']: db.execute('INSERT INTO attendance VALUES (?,?,?) ON CONFLICT(lesson_id,student_id) DO UPDATE SET status=excluded.status',(lid,m['student_id'],m['status']))
        else: db.execute('DELETE FROM attendance WHERE lesson_id=? AND student_id=?',(lid,m['student_id']))

def csv_report(db,lid):
    lesson=db.execute('SELECT * FROM lessons WHERE id=?',(lid,)).fetchone()
    if not lesson: raise LookupError('Занятие не найдено')
    out=io.StringIO(); w=csv.writer(out,delimiter=';'); w.writerow(['Дата','Время','Дисциплина','Студент','Статус'])
    def safe(s): return "'"+s if s.startswith(('=','+','-','@','\t','\r','\n')) else s
    for r in db.execute('SELECT s.name,a.status FROM students s LEFT JOIN attendance a ON s.id=a.student_id AND a.lesson_id=? ORDER BY s.name,s.id',(lid,)):
        w.writerow([lesson['day'],lesson['time'],safe(lesson['subject']),safe(r['name']),STATUS.get(r['status'],'Не отмечено')])
    return out.getvalue().encode('utf-8-sig')

class Handler(BaseHTTPRequestHandler):
    def send_data(self,code,data,ctype='application/json; charset=utf-8',headers=None):
        self.send_response(code); self.send_header('Content-Type',ctype); self.send_header('Content-Length',str(len(data))); self.send_header('X-Content-Type-Options','nosniff'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; frame-ancestors 'none'")
        for k,v in (headers or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(data)
    def json(self,code,obj): self.send_data(code,json.dumps(obj,ensure_ascii=False).encode())
    def dispatch(self,method):
        try:
            u=urlsplit(self.path); path=u.path
            if method=='GET' and path in ('/','/style.css','/app.js'):
                f={'/':('index.html','text/html'),'/style.css':('style.css','text/css'),'/app.js':('app.js','text/javascript')}[path]; self.send_data(200,(ROOT/'static'/f[0]).read_bytes(),f[1]+'; charset=utf-8'); return
            with closing(connect(self.server.db_path)) as db, db:
                if method=='GET' and path=='/api/state': result=snapshot(db)
                elif method=='GET' and path=='/api/export':
                    lid=int(parse_qs(u.query).get('lesson_id',['0'])[0]); self.send_data(200,csv_report(db,lid),'text/csv; charset=utf-8',{'Content-Disposition':f'attachment; filename="attendance-{lid}.csv"'}); return
                elif method=='POST':
                    if self.headers.get('Origin') not in (None,'http://'+self.headers.get('Host','')): self.json(403,{'error':'Недопустимый источник запроса'}); return
                    if self.headers.get_content_type()!='application/json': raise ValueError('Ожидается JSON')
                    size=int(self.headers.get('Content-Length','0'))
                    if not 0<size<=262144: raise ValueError('Недопустимый размер запроса')
                    d=json.loads(self.rfile.read(size))
                    if not isinstance(d,dict): raise ValueError('Ожидается объект JSON')
                    if path=='/api/attendance': attendance(db,d); result={'ok':True}
                    elif path=='/api/delete':
                        kind=d.get('kind'); i=ident(d.get('id'))
                        if kind not in KINDS: raise ValueError('Неизвестный раздел')
                        if not db.execute(f'DELETE FROM {kind} WHERE id=?',(i,)).rowcount: raise LookupError('Запись не найдена')
                        result={'ok':True}
                    elif path.startswith('/api/') and path[5:] in KINDS: result={'id':save(db,path[5:],d)}
                    else: raise LookupError('Маршрут не найден')
                else: raise LookupError('Маршрут не найден')
            self.json(200,result)
        except (ValueError,TypeError,KeyError) as e: self.json(400,{'error':str(e) or 'Некорректные данные'})
        except LookupError as e: self.json(404,{'error':str(e)})
        except sqlite3.IntegrityError: self.json(409,{'error':'Конфликт данных: проверьте дату и время занятия'})
        except sqlite3.Error: self.json(500,{'error':'Ошибка базы данных'})
    def do_GET(self): self.dispatch('GET')
    def do_POST(self): self.dispatch('POST')

def make_server(path,host='127.0.0.1',port=8000,demo=True):
    initialize(path,demo); s=ThreadingHTTPServer((host,port),Handler); s.db_path=path; return s

if __name__=='__main__':
    p=argparse.ArgumentParser(description='Цифровой помощник старосты'); p.add_argument('--port',type=int,default=8000); p.add_argument('--db',type=Path,default=ROOT/'starosta.db'); p.add_argument('--empty',action='store_true',help='Без демонстрационных записей при первом запуске'); a=p.parse_args()
    with make_server(a.db,port=a.port,demo=not a.empty) as s:
        print(f'Откройте http://127.0.0.1:{a.port}',flush=True)
        try: s.serve_forever()
        except KeyboardInterrupt: pass
