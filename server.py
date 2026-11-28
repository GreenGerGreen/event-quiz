#!/usr/bin/env python3
import os, json, time, secrets, threading, socket, io, re, mimetypes, hmac, random
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import qrcode
BASE=Path(__file__).resolve().parent
DATA=Path(os.getenv('QUIZ_DATA_DIR',str(BASE/'data'))); DATA.mkdir(parents=True,exist_ok=True)
PORT=int(os.getenv('PORT','8000')); PASSWORD=os.getenv('ADMIN_PASSWORD') or secrets.token_urlsafe(9)
PUBLIC=os.getenv('PUBLIC_URL','').rstrip('/')
LOCK=threading.RLock(); ROOMS={}; ADMINS=set(); AVATARS=list(range(40))
DEMO={'id':'demo','title':'Большая викторина','questions':[
 {'text':'Какая планета известна как Красная планета?','options':['Венера','Марс','Юпитер','Сатурн'],'correct':[1],'mode':'any','seconds':30,'points':1000,'speed':500,'super':False,'multiplier':2},
 {'text':'Какие из этих животных относятся к млекопитающим?','options':['Дельфин','Акула','Летучая мышь','Осьминог'],'correct':[0,2],'mode':'all','seconds':35,'points':1000,'speed':500,'super':False,'multiplier':2},
 {'text':'Сколько цветов в радуге?','options':['Пять','Шесть','Семь','Восемь'],'correct':[2],'mode':'any','seconds':20,'points':1000,'speed':500,'super':True,'multiplier':3}]}
try: QUIZZES=json.loads((DATA/'quizzes.json').read_text())
except (OSError,ValueError): QUIZZES=[DEMO]
def save():
 p=DATA/'quizzes.tmp'; p.write_text(json.dumps(QUIZZES,ensure_ascii=False,indent=2),encoding='utf-8'); p.replace(DATA/'quizzes.json')
def lan():
 try:
  with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as s:
   s.connect(('8.8.8.8',80)); return s.getsockname()[0]
 except OSError: return '127.0.0.1'
def now(): return time.time()
def clean(s,n): return str(s).strip()[:n]
def image_data(value):
 value=str(value or '')
 if not value:return ''
 if len(value)>4_000_000 or not re.fullmatch(r'data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+',value):raise ValueError('Используйте JPG, PNG или WebP до 3 МБ.')
 return value
THEMES=('universal','formal','party','evening','emerald','neon')
def normquiz(x):
 title=clean(x.get('title',''),100)
 if not title: raise ValueError('Введите название викторины.')
 qs=[]
 for i,q in enumerate(x.get('questions',[])):
  t=clean(q.get('text',''),500); opts=[clean(a,180) for a in q.get('options',[])]
  cor=sorted(set(int(a) for a in q.get('correct',[])))
  if not t or len(opts)<2 or not all(opts) or not cor or any(a<0 or a>=len(opts) for a in cor): raise ValueError(f'Вопрос {i+1}: заполните вопрос, минимум два ответа и отметьте правильные.')
  if len(opts)>30: raise ValueError('Не более 30 ответов на вопрос.')
  def integer(k,d,lo,hi): return max(lo,min(hi,int(q.get(k,d))))
  qs.append(dict(text=t,options=opts,correct=cor,mode='all' if q.get('mode')=='all' and len(cor)>1 else 'any',seconds=integer('seconds',30,3,600),points=integer('points',1000,0,100000),speed=integer('speed',500,0,100000),super=bool(q.get('super')),multiplier=integer('multiplier',2,2,10),image=image_data(q.get('image'))))
 if not qs or len(qs)>200: raise ValueError('Добавьте от 1 до 200 вопросов.')
 return {'id':clean(x.get('id') or secrets.token_hex(6),40),'title':title,'questions':qs,'theme':x.get('theme') if x.get('theme') in THEMES else 'universal','background':image_data(x.get('background'))}
def finish(r):
 if r['phase']!='question': return
 r['previousOrder']=[p['id'] for p in sorted(r['players'].values(),key=lambda p:(-p['score'],-p['speedTotal'],p['joined']))]; q=r['quiz']['questions'][r['index']]; correct=set(q['correct']); mul=q['multiplier'] if q['super'] else 1
 for p in r['players'].values():
  p['lastBase']=p['lastSpeed']=0; p['lastCorrect']=False
  a=r['answers'].get(p['id']); good=a and (set(a['choices'])==correct if q['mode']=='all' else len(a['choices'])==1 and a['choices'][0] in correct)
  if good:
   b=q['points']*mul; sp=round(q['speed']*mul*max(0,min(1,(r['deadline']-a['at'])/q['seconds'])))
   p['lastBase']=b;p['lastSpeed']=sp;p['lastCorrect']=True;p['score']+=b+sp;p['speedTotal']+=sp
 r['phase']='reveal';r['revealUntil']=now()+5

def tick(r):
 if r['phase']=='question' and now()>=r['deadline']: finish(r)
 if r['phase']=='reveal' and now()>=r['revealUntil']: r['phase']='final' if r['index']+1==len(r['quiz']['questions']) else 'ranking'
def startq(r):
 r['index']+=1;r['answers']={};r['phase']='question';r['deadline']=now()+r['quiz']['questions'][r['index']]['seconds']
 for p in r['players'].values(): p['lastBase']=p['lastSpeed']=0;p['lastCorrect']=False

def view(r,token='',admin=False):
 tick(r); players=list(r['players'].values()); p=next((p for p in players if p['token']==token),None); used={p['avatar'] for p in players}; phase=r['phase']; q=None; counts=[]; answered=None
 if r['index']>=0:
  orig=r['quiz']['questions'][r['index']]; q={k:v for k,v in orig.items() if k!='correct'}
  if phase in ('reveal','ranking','final'): q['correct']=orig['correct']
  counts=[sum(i in a['choices'] for a in r['answers'].values()) for i in range(len(q['options']))]
  if p: answered=r['answers'].get(p['id'])
 ranking=sorted(players,key=lambda p:(-p['score'],-p['speedTotal'],p['joined']))
 def pub(p): return {k:p[k] for k in ('id','name','avatar','score','speedTotal','lastBase','lastSpeed','lastCorrect')}
 return dict(code=r['code'],title=r['quiz']['title'],theme=r['quiz'].get('theme','universal'),background=r['quiz'].get('background',''),previousOrder=r.get('previousOrder',[]),phase=phase,index=r['index'],total=len(r['quiz']['questions']),question=q,counts=counts,answerCount=len(r['answers']),deadline=r['deadline'],serverTime=now(),players=[pub(p) for p in players],ranking=[pub(p) for p in ranking],available=[a for a in AVATARS if a not in used],chat=r['chat'][-60:] if phase=='lobby' else [],me=pub(p) if p else None,answered=answered['choices'] if answered else None,admin=admin)
class Handler(BaseHTTPRequestHandler):
 def log_message(self,*a): pass
 def reply(self,obj,status=200):
  b=json.dumps(obj,ensure_ascii=False).encode(); self.send_response(status);self.send_header('Content-Type','application/json; charset=utf-8');self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def auth(self): return self.headers.get('Authorization','').removeprefix('Bearer ') in ADMINS
 def origin(self):
  if PUBLIC:return PUBLIC
  host=self.headers.get('Host',f'localhost:{PORT}');proto=self.headers.get('X-Forwarded-Proto','http').split(',')[0]
  if host.split(':')[0] in ('localhost','127.0.0.1','0.0.0.0'):host=f'{lan()}:{PORT}'
  return f'{proto}://{host}'
 def do_GET(self):
  u=urlparse(self.path);p=u.path; args=parse_qs(u.query);get=lambda k:args.get(k,[''])[0]
  try:
   with LOCK:
    if p=='/api/quizzes':
     if not self.auth():return self.reply({'error':'Войдите как ведущий.'},401)
     return self.reply(QUIZZES)
    if p=='/api/state':
     r=ROOMS.get(get('code'))
     if not r:return self.reply({'error':'Комната не найдена или уже закрыта.'},404)
     return self.reply(view(r,get('token'),self.auth()))
    if p=='/api/qr':
     code=get('code')
     if code not in ROOMS:return self.reply({'error':'Комната не найдена.'},404)
     im=qrcode.make(self.origin()+'/?join='+code);buf=io.BytesIO();im.save(buf,format='PNG');b=buf.getvalue();self.send_response(200);self.send_header('Content-Type','image/png');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b);return
   if p=='/':f=BASE/'static/index.html'
   elif p.startswith('/static/'):f=(BASE/p.lstrip('/')).resolve();f.relative_to(BASE/'static')
   else:return self.reply({'error':'Страница не найдена.'},404)
   b=f.read_bytes(); self.send_response(200);self.send_header('Content-Type',mimetypes.guess_type(f)[0] or 'application/octet-stream');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
  except (FileNotFoundError,ValueError):self.reply({'error':'Страница не найдена.'},404)
  except (BrokenPipeError,ConnectionResetError):pass
 def do_POST(self):
  try:
   length=int(self.headers.get('Content-Length','0'))
   if length>24_000_000:return self.reply({'error':'Слишком большой запрос.'},413)
   x=json.loads(self.rfile.read(length) or b'{}');p=urlparse(self.path).path
   with LOCK:
    if p=='/api/login':
     if not hmac.compare_digest(str(x.get('password','')).encode(),PASSWORD.encode()):return self.reply({'error':'Неверный пароль.'},401)
     t=secrets.token_urlsafe(32);ADMINS.add(t);return self.reply({'token':t})
    if p in ('/api/save','/api/delete','/api/create','/api/control') and not self.auth():return self.reply({'error':'Требуется вход ведущего.'},401)
    if p=='/api/save':
     q=normquiz(x);QUIZZES[:]=[a for a in QUIZZES if a['id']!=q['id']]+[q];save();return self.reply(q)
    if p=='/api/delete':
     QUIZZES[:]=[a for a in QUIZZES if a['id']!=x.get('id')];save();return self.reply({'ok':True})
    if p=='/api/create':
     q=next((q for q in QUIZZES if q['id']==x.get('id')),None)
     if not q:raise ValueError('Викторина не найдена.')
     code=str(random.randint(100000,999999))
     while code in ROOMS:code=str(random.randint(100000,999999))
     ROOMS[code]=dict(code=code,quiz=json.loads(json.dumps(q)),phase='lobby',index=-1,deadline=0,players={},answers={},chat=[],revealUntil=0)
     return self.reply({'code':code,'url':self.origin()+'/?join='+code})
    r=ROOMS.get(str(x.get('code','')))
    if not r:return self.reply({'error':'Комната не найдена.'},404)
    tick(r)
    if p=='/api/control':
     act=x.get('action');phase=r['phase']
     if act=='start' and phase=='lobby':startq(r)
     elif act=='finish' and phase=='question':finish(r)
     elif act=='ranking' and phase=='reveal':r['phase']='final' if r['index']+1==len(r['quiz']['questions']) else 'ranking'
     elif act=='next' and phase in ('ranking','reveal'):
      if r['index']+1<len(r['quiz']['questions']):startq(r)
      else:r['phase']='final'
     elif act=='close':del ROOMS[r['code']];return self.reply({'ok':True})
     return self.reply(view(r,admin=True))
    if p=='/api/join':
     if r['phase']=='final':raise ValueError('Викторина уже завершена.')
     name=clean(x.get('name',''),24);a=int(x.get('avatar',-1))
     if not name:raise ValueError('Введите имя.')
     if a not in AVATARS or any(p['avatar']==a for p in r['players'].values()):raise ValueError('Этот аватар уже занят. Выберите другой.')
     if any(p['name'].casefold()==name.casefold() for p in r['players'].values()):raise ValueError('Это имя уже занято.')
     pid=secrets.token_hex(8);t=secrets.token_urlsafe(24);r['players'][pid]=dict(id=pid,token=t,name=name,avatar=a,score=0,speedTotal=0,lastBase=0,lastSpeed=0,lastCorrect=False,joined=now());return self.reply({'token':t,'state':view(r,t)})
    player=next((p for p in r['players'].values() if p['token']==x.get('token')),None)
    if not player:return self.reply({'error':'Войдите в комнату.'},401)
    if p=='/api/chat':
     if r['phase']!='lobby':raise ValueError('Чат закрыт.')
     msg=clean(x.get('message',''),200)
     if msg:
      if now()-player.get('lastChat',0)<1:raise ValueError('Подождите секунду.')
      player['lastChat']=now();r['chat'].append(dict(name=player['name'],avatar=player['avatar'],message=msg));r['chat']=r['chat'][-100:]
     return self.reply({'ok':True})
    if p=='/api/answer':
     if r['phase']!='question' or int(x.get('index',-1))!=r['index']:raise ValueError('Время ответа истекло.')
     if player['id'] in r['answers']:raise ValueError('Ответ уже принят.')
     q=r['quiz']['questions'][r['index']];choices=sorted(set(int(i) for i in x.get('choices',[])))
     if not choices or any(i<0 or i>=len(q['options']) for i in choices) or (q['mode']=='any' and len(choices)!=1):raise ValueError('Выберите допустимый ответ.')
     r['answers'][player['id']]=dict(choices=choices,at=now());return self.reply(view(r,player['token']))
    return self.reply({'error':'Действие не найдено.'},404)
  except (ValueError,TypeError,KeyError,AttributeError) as e:self.reply({'error':str(e) or 'Проверьте данные.'},400)
  except (BrokenPipeError,ConnectionResetError):pass
if __name__=='__main__':
 print(f'\nВикторина: http://localhost:{PORT}\nТелефоны в одной сети: http://{lan()}:{PORT}\nПароль ведущего: {PASSWORD}\n',flush=True)
 ThreadingHTTPServer(('0.0.0.0',PORT),Handler).serve_forever()
