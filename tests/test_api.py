import unittest, tempfile, threading, json, urllib.request, urllib.error, csv, io
from pathlib import Path
from server import make_server, connect

class API(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.path=Path(self.tmp.name)/'test.db'; self.s=make_server(self.path,port=0,demo=False); self.t=threading.Thread(target=self.s.serve_forever,daemon=True); self.t.start(); self.url=f'http://127.0.0.1:{self.s.server_port}'
    def tearDown(self):
        self.s.shutdown(); self.s.server_close(); self.t.join(); self.tmp.cleanup()
    def request(self,p,d=None):
        req=urllib.request.Request(self.url+p,data=None if d is None else json.dumps(d).encode(),headers={'Content-Type':'application/json'} if d is not None else {})
        try:
            with urllib.request.urlopen(req) as r:return r.status,r.read()
        except urllib.error.HTTPError as e:return e.code,e.read()
    def post(self,k,d,code=200):
        s,b=self.request('/api/'+k,d); self.assertEqual(s,code,b);return json.loads(b)
    def state(self):return json.loads(self.request('/api/state')[1])
    def student(self,name='Тестовый студент'):return self.post('students',{'name':name})['id']
    def lesson(self):return self.post('lessons',{'day':'2026-12-07','time':'09:00','subject':'Информатика'})['id']
    def test_01_empty_start(self): self.assertTrue(all(not v for v in self.state().values()))
    def test_02_student_crud(self):
        i=self.student();self.post('students',{'id':i,'name':'Изменённое имя'});self.assertEqual(self.state()['students'][0]['name'],'Изменённое имя');self.post('delete',{'kind':'students','id':i});self.assertFalse(self.state()['students'])
    def test_03_blank_name(self): self.post('students',{'name':'  '},400);self.assertFalse(self.state()['students'])
    def test_04_duplicate_lesson(self):self.lesson();self.post('lessons',{'day':'2026-12-07','time':'09:00','subject':'Другая'},409);self.assertEqual(len(self.state()['lessons']),1)
    def test_05_invalid_date(self):self.post('lessons',{'day':'2026-02-30','time':'09:00','subject':'X'},400)
    def test_06_invalid_time(self):self.post('lessons',{'day':'2026-12-07','time':'25:00','subject':'X'},400)
    def test_07_attendance_upsert(self):
        i=self.student(); l=self.lesson(); self.post('attendance',{'lesson_id':l,'marks':[{'student_id':i,'status':'present'}]});self.post('attendance',{'lesson_id':l,'marks':[{'student_id':i,'status':'late'}]});self.assertEqual(self.state()['attendance'],[{'lesson_id':l,'student_id':i,'status':'late'}]);self.post('attendance',{'lesson_id':l,'marks':[{'student_id':i,'status':''}]});self.assertFalse(self.state()['attendance'])
    def test_08_atomic_invalid_batch(self):
        i=self.student();j=self.student('Второй');l=self.lesson();self.post('attendance',{'lesson_id':l,'marks':[{'student_id':i,'status':'present'},{'student_id':j,'status':'bad'}]},400);self.assertFalse(self.state()['attendance'])
    def test_09_cascade(self):
        i=self.student();l=self.lesson();self.post('attendance',{'lesson_id':l,'marks':[{'student_id':i,'status':'present'}]});self.post('delete',{'kind':'lessons','id':l});self.assertFalse(self.state()['attendance'])
    def test_10_export(self):
        i=self.student('=1+1');self.student('Другой');l=self.lesson();self.post('attendance',{'lesson_id':l,'marks':[{'student_id':i,'status':'absent'}]});code,b=self.request(f'/api/export?lesson_id={l}');self.assertEqual(code,200);rows=list(csv.reader(io.StringIO(b.decode('utf-8-sig')),delimiter=';'));self.assertEqual(len(rows),3);self.assertIn(["2026-12-07","09:00","Информатика","'=1+1","Отсутствовал"],rows);self.assertTrue(any(r[-1]=='Не отмечено' for r in rows))
    def test_11_tasks(self):
        d={'title':'Сдать отчёт','due':'2026-12-08','subject':'КП'};i=self.post('tasks',d)['id'];self.post('tasks',{**d,'id':i,'done':1});self.assertEqual(self.state()['tasks'][0]['done'],1);self.post('delete',{'kind':'tasks','id':i});self.assertFalse(self.state()['tasks'])
    def test_12_announcements(self):
        i=self.post('announcements',{'title':'Новость','body':'Перенос','day':'2026-12-07'})['id'];self.assertEqual(self.state()['announcements'][0]['body'],'Перенос');self.post('announcements',{'id':i,'title':'Новость','body':'Отмена','day':'2026-12-07'});self.assertEqual(self.state()['announcements'][0]['body'],'Отмена')
    def test_13_persistence(self):
        self.student();self.s.shutdown();self.s.server_close();self.t.join();self.s=make_server(self.path,port=0,demo=True);self.t=threading.Thread(target=self.s.serve_forever,daemon=True);self.t.start();self.url=f'http://127.0.0.1:{self.s.server_port}';self.assertEqual(len(self.state()['students']),1)
    def test_14_missing_id(self):self.post('delete',{'kind':'students','id':999},404)
    def test_15_origin(self):
        req=urllib.request.Request(self.url+'/api/students',data=b'{"name":"x"}',headers={'Content-Type':'application/json','Origin':'https://other.example'}); 
        with self.assertRaises(urllib.error.HTTPError) as e:urllib.request.urlopen(req)
        self.assertEqual(e.exception.code,403)
if __name__=='__main__': unittest.main(verbosity=2)
