"""JECRC Library Management System. Run with Python 3.9 or later."""
import csv
import hashlib
import hmac
import io
import secrets
import sqlite3
import threading
import webbrowser
from contextlib import closing
from datetime import date, timedelta
from html import escape
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent
DATABASE = ROOT / 'library.db'
sessions = {}
today = date.today


def connect():
    db = sqlite3.connect(DATABASE)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


def digest(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 180000).hex()


def add_user(db, name, role, password):
    salt = secrets.token_hex(16)
    db.execute('INSERT INTO users VALUES(?,?,?,?)', (name, role, salt, digest(password, salt)))


def initialize():
    with closing(connect()) as db, db:
        db.executescript((ROOT / 'schema.sql').read_text())
        if db.execute('SELECT COUNT(*) FROM users').fetchone()[0]:
            return
        for name, role in [('admin','Admin'), ('librarian','Librarian'), ('student','Student'), ('faculty','Faculty')]:
            add_user(db, name, role, 'Library@123')
        for title, author, subject, shelf in [
            ('The C Programming Language','Kernighan & Ritchie','Programming','A-01'),
            ('Introduction to Algorithms','Cormen et al.','Algorithms','A-02'),
            ('Software Engineering','Ian Sommerville','Software design','B-01'),
            ('Database System Concepts','Silberschatz et al.','Databases','B-02')]:
            book = db.execute('INSERT INTO books(title,author,subject) VALUES(?,?,?)',(title,author,subject)).lastrowid
            db.execute('INSERT INTO copies(book,shelf) VALUES(?,?)',(book,shelf))
        db.execute('INSERT INTO loans(copy,member,due) VALUES(1,?,?)',('student',today()-timedelta(days=3)))


def e(value):
    return escape(str(value), quote=True)


def field(name, label, kind='text', value=''):
    return f'<label>{e(label)}<input required name="{name}" type="{kind}" value="{e(value)}" maxlength="160"></label>'


def select(name, label, choices):
    options = ''.join(f'<option value="{e(k)}">{e(v)}</option>' for k,v in choices)
    return f'<label>{label}<select name="{name}" required>{options}</select></label>'


def table(headers, rows):
    body = ''.join('<tr>'+''.join('<td>'+e(v)+'</td>' for v in row)+'</tr>' for row in rows)
    return '<div class="scroll"><table><thead><tr>'+''.join('<th>'+e(h)+'</th>' for h in headers)+'</tr></thead><tbody>'+body+'</tbody></table></div>' if body else '<p>No records yet.</p>'


LEDGER = """SELECT l.id,b.title,c.id,l.member,l.due,coalesce(l.returned,'On loan'),
    l.fine,l.paid FROM loans l JOIN copies c ON l.copy=c.id JOIN books b ON c.book=b.id"""
HEAD = ['Loan','Title','Copy','Member','Due','Return','Fine ₹','Paid ₹']


def page(db, session, query, message=''):
    user, role, token = session
    staff = role in ('Admin','Librarian')
    def form(action, fields, button):
        return f'<form method="post"><input type="hidden" name="action" value="{action}"><input type="hidden" name="token" value="{token}">{fields}<button>{e(button)}</button></form>'
    def panel(title, content):
        return '<section><h2>'+e(title)+'</h2>'+content+'</section>'
    nav = [('catalog','Catalogue')]
    if user:
        nav.append(('desk','Circulation' if staff else 'My account'))
    if staff:
        nav += [('stock','Inventory'),('reports','Reports')]
    if role=='Admin':
        nav.append(('admin','Administration'))
    tab = query.get('tab','catalog')
    if tab not in dict(nav):
        tab='catalog'
    controls = form('logout','', 'Sign out') if user else ''
    content = ''
    if tab=='catalog':
        q = query.get('q','')
        rows = db.execute("""SELECT b.id,b.title,b.author,b.subject,c.id,c.shelf,
            CASE WHEN l.id IS NULL THEN 'On shelf' ELSE 'On loan' END FROM books b
            JOIN copies c ON c.book=b.id LEFT JOIN loans l ON l.copy=c.id AND l.returned IS NULL
            WHERE (b.title || ' ' || b.author || ' ' || b.subject) LIKE ? ORDER BY b.title,c.id""",('%'+q+'%',))
        content=panel('Public access catalogue','<form method="get"><label>Title, author or subject<input name="q" value="'+e(q)+'"></label><button>Search</button><a href="/">Clear</a></form>'+table(['Book','Title','Author','Subject','Copy','Shelf','Availability'],rows))
        if not user:
            content += panel('Sign in',form('login',field('name','Username')+field('password','Password','password'),'Sign in'))
            content += panel('Student registration',form('register',field('name','Choose username')+field('password','Password (8+ characters)','password'),'Register'))
    elif tab=='desk':
        members = list(db.execute("SELECT name,name FROM users WHERE role IN ('Student','Faculty') ORDER BY name"))
        if staff:
            available=db.execute('SELECT c.id,b.title || " · copy " || c.id FROM copies c JOIN books b ON b.id=c.book WHERE c.id NOT IN (SELECT copy FROM loans WHERE returned IS NULL)')
            content +=panel('Issue a copy',form('issue',select('member','Member',members)+select('copy','Available copy',available),'Issue book'))
        else:
            content+=panel('Library card',f'<strong>{e(user)}</strong> · {e(role)} membership')
        filt,args=('',()) if staff else (' WHERE l.member=?',(user,))
        content+=panel('Loan ledger',table(HEAD,db.execute(LEDGER+filt+' ORDER BY l.id DESC',args)))
        active=list(db.execute("SELECT id,id || ' · ' || member FROM loans l WHERE returned IS NULL"+('' if staff else ' AND member=?'),args))
        if active:
            content+=panel('Manage loan',form('renew',select('id','Active loan',active),'Renew')+(form('return',select('id','Active loan',active),'Return copy') if staff else ''))
        if staff:
            balances=list(db.execute("SELECT id,id || ' · ' || member || ' · ₹' || (fine-paid) FROM loans WHERE fine>paid"))
            if balances:
                content+=panel('Record cash payment',form('pay',select('id','Outstanding balance',balances),'Collect full balance'))
        else:
            content+=panel('Reserve a title',form('hold',select('book','Title',db.execute('SELECT id,title FROM books ORDER BY title')),'Join queue'))
        holds=list(db.execute('SELECT h.id,b.title,h.member FROM holds h JOIN books b ON b.id=h.book'+('' if staff else ' WHERE h.member=?')+' ORDER BY h.id',args))
        content+=panel('Reservation queue',table(['Queue ticket','Title','Member'],holds)+(form('cancel',select('id','Ticket',[(r[0],r[0]) for r in holds]),'Cancel reservation') if holds else ''))
        content+=panel('Activity notifications',table(['Time (UTC)','Member','Message'],db.execute('SELECT stamp,member,event FROM activity'+('' if staff else ' WHERE member=?')+' ORDER BY id DESC LIMIT 40',args)))
    elif tab=='stock':
        content=panel('Catalogue a new title',form('book',field('title','Title')+field('author','Author')+field('subject','Subject')+field('shelf','First copy shelf'),'Add title and copy'))
        content+=panel('Receive another copy',form('copy',select('book','Title',db.execute('SELECT id,title FROM books'))+field('shelf','Shelf')+field('source','Vendor or donor'),'Receive copy'))
    elif tab=='reports':
        metrics=[(label,db.execute(sql).fetchone()[0]) for label,sql in [('Physical copies','select count(*) from copies'),('Active loans','select count(*) from loans where returned is null'),('Overdue loans',"select count(*) from loans where returned is null and due<date('now','localtime')"),('Cash collected (₹)','select coalesce(sum(paid),0) from loans'),('Outstanding fines (₹)','select coalesce(sum(fine-paid),0) from loans')]]
        content=panel('Library summary',table(['Measure','Total'],metrics))+panel('Circulation report','<a href="/report.csv">Download CSV for Excel</a> · <button onclick="window.print()">Print / save PDF</button>'+table(HEAD,db.execute(LEDGER)))
    elif tab=='admin':
        content=panel('Borrowing policy',form('policy',''.join(field(key,label,'number',value) for (key,value),label in zip(db.execute('SELECT key,value FROM policy ORDER BY key'),['Daily fine (₹)','Loan days'])),'Save policy'))
        content+=panel('Create account',form('account',field('name','Username')+field('password','Password (8+ characters)','password')+select('role','Role',[(r,r) for r in ['Student','Faculty','Librarian','Admin']]),'Create'))
        content+=panel('User directory',table(['Username','Role'],db.execute('SELECT name,role FROM users')))
        content+=panel('Audit history',table(['UTC','Actor','Action'],db.execute('SELECT stamp,actor,event FROM activity ORDER BY id DESC LIMIT 100')))
    links=''.join(f'<a class="{("selected" if k==tab else "")}" href="/?tab={k}">{v}</a>' for k,v in nav)
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>JECRC Library</title><link rel="stylesheet" href="/style.css"><header><div><small>JECRC · JAIPUR</small><h1>Library Management System</h1></div><div>'+e(user or 'Public catalogue')+' '+e(role)+' '+controls+'</div></header><main><nav>'+links+'</nav>'+('<p class="notice" role="status">'+e(message)+'</p>' if message else '')+content+'</main></html>')


def perform(db, user, role, data):
    def val(key):
        value=data.get(key,'').strip()
        if not value or len(value)>160:
            raise ValueError('Complete all fields (maximum 160 characters).')
        return value
    action=val('action')
    staff=role in ('Admin','Librarian')
    allowed={'Admin':{'account','policy'},'Student':{'hold'},'Faculty':{'hold'}}.get(role,set()).copy()
    if staff:
        allowed.update(('issue','return','pay','book','copy'))
    if user:
        allowed.update(('renew','cancel'))
    if action not in allowed:
        raise ValueError('Your role cannot perform this action.')
    member=user
    policy=dict(db.execute('SELECT key,value FROM policy'))
    if action=='account':
        target=val('role')
        if target not in ('Admin','Librarian','Faculty','Student'):
            raise ValueError('Unknown role.')
        register(db,val('name'),target,val('password'))
        msg='Created account '+val('name')
    elif action=='policy':
        for key in ('daily','days'):
            n=int(val(key))
            if not 1<=n<=365:
                raise ValueError('Enter a value from 1 to 365.')
            db.execute('UPDATE policy SET value=? WHERE key=?',(n,key))
        msg='Borrowing policy updated.'
    elif action in ('book','copy'):
        book=(db.execute('INSERT INTO books(title,author,subject) VALUES(?,?,?)',(val('title'),val('author'),val('subject'))).lastrowid if action=='book' else val('book'))
        copy=db.execute('INSERT INTO copies(book,shelf,source) VALUES(?,?,?)',(book,val('shelf'),val('source') if action=='copy' else 'Catalogue entry')).lastrowid
        msg=f'Received copy {copy}.'
    elif action=='hold':
        db.execute('INSERT INTO holds(book,member) VALUES(?,?)',(val('book'),user))
        msg='Reservation added to queue for book '+val('book')
    elif action=='cancel':
        ticket=db.execute('SELECT * FROM holds WHERE id=?',(val('id'),)).fetchone()
        if not ticket or (not staff and ticket['member']!=user):
            raise ValueError('Reservation unavailable.')
        member=ticket['member']
        db.execute('DELETE FROM holds WHERE id=?',(ticket['id'],))
        msg='Cancelled ticket '+val('id')
    elif action=='issue':
        member=val('member')
        copy=val('copy')
        if not db.execute("SELECT 1 FROM users WHERE name=? AND role IN ('Student','Faculty')",(member,)).fetchone():
            raise ValueError('Select a registered borrower.')
        first=db.execute('SELECT h.id,h.member FROM holds h JOIN copies c ON h.book=c.book WHERE c.id=? ORDER BY h.id LIMIT 1',(copy,)).fetchone()
        if first and first['member']!=member:
            raise ValueError('Next reservation belongs to '+first['member'])
        due=today()+timedelta(days=policy['days'])
        db.execute('INSERT INTO loans(copy,member,due) VALUES(?,?,?)',(copy,member,due))
        if first:
            db.execute('DELETE FROM holds WHERE id=?',(first['id'],))
        msg=f'Issued copy {copy} to {member}. Due {due}.'
    else:
        loan=db.execute('SELECT * FROM loans WHERE id=?',(val('id'),)).fetchone()
        if not loan or (not staff and loan['member']!=user):
            raise ValueError('Loan unavailable.')
        member=loan['member']
        if action=='pay':
            amount=loan['fine']-loan['paid']
            if amount<=0:
                raise ValueError('No outstanding balance.')
            db.execute('UPDATE loans SET paid=fine WHERE id=?',(loan['id'],))
            msg=f"Cash receipt R-{loan['id']} for ₹{amount}."
        else:
            if loan['returned']:
                raise ValueError('Loan already closed.')
            due=date.fromisoformat(loan['due'])
            if action=='renew':
                waiting=db.execute('SELECT 1 FROM holds h JOIN copies c ON c.book=h.book WHERE c.id=?',(loan['copy'],)).fetchone()
                if waiting or due<today() or loan['renewed']:
                    raise ValueError('Renewal blocked by a reservation, overdue date or prior renewal.')
                due+=timedelta(days=policy['days'])
                db.execute('UPDATE loans SET due=?,renewed=1 WHERE id=?',(due,loan['id']))
                msg=f"Renewed loan {loan['id']} through {due}."
            else:
                fine=max(0,(today()-due).days)*policy['daily']
                db.execute('UPDATE loans SET returned=?,fine=? WHERE id=?',(today(),fine,loan['id']))
                msg=f"Returned copy {loan['copy']}. Fine ₹{fine}."
                next_member=db.execute('SELECT h.member FROM holds h JOIN copies c ON c.book=h.book WHERE c.id=? ORDER BY h.id LIMIT 1',(loan['copy'],)).fetchone()
                if next_member:
                    db.execute('INSERT INTO activity(actor,member,event) VALUES(?,?,?)',(user,next_member[0],'Reserved title ready for collection (copy '+str(loan['copy'])+').'))
    db.execute('INSERT INTO activity(actor,member,event) VALUES(?,?,?)',(user,member,msg))
    return msg


def register(db,name,role,password):
    if not name or len(name)>60 or not name.replace('_','').isalnum() or not 8<=len(password)<=160:
        raise ValueError('Use letters, numbers or underscores for the username and 8–160 characters for the password.')
    add_user(db,name,role,password)


class Handler(BaseHTTPRequestHandler):
    def session(self):
        cookie=SimpleCookie()
        cookie.load(self.headers.get('Cookie',''))
        sid=cookie['sid'].value if 'sid' in cookie else ''
        if sid not in sessions:
            sid=secrets.token_urlsafe(32)
            sessions[sid]=('','',secrets.token_urlsafe(32))
        return sid

    def send(self,body,kind,sid):
        self.send_response(200)
        self.send_header('Content-Type',kind)
        self.send_header('Cache-Control','no-store')
        self.send_header('Set-Cookie','sid='+sid+'; HttpOnly; SameSite=Strict; Path=/')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        sid=self.session()
        parts=urlsplit(self.path)
        with closing(connect()) as db:
            if parts.path=='/style.css':
                return self.send((ROOT/'style.css').read_bytes(),'text/css',sid)
            if parts.path=='/report.csv' and sessions[sid][1] in ('Admin','Librarian'):
                out=io.StringIO()
                writer=csv.writer(out)
                writer.writerow(HEAD)
                for row in db.execute(LEDGER):
                    writer.writerow([("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for v in row])
                return self.send(out.getvalue().encode('utf-8-sig'),'text/csv; charset=utf-8',sid)
            if parts.path!='/':
                return self.send_error(404)
            q={k:v[0] for k,v in parse_qs(parts.query).items()}
            self.send(page(db,sessions[sid],q,q.get('msg','')).encode(),'text/html; charset=utf-8',sid)

    def do_POST(self):
        sid=self.session()
        user,role,token=sessions[sid]
        length=int(self.headers.get('Content-Length',0))
        if length>8192:
            return self.send_error(413)
        data={k:v[0] for k,v in parse_qs(self.rfile.read(length).decode()).items()}
        if not hmac.compare_digest(data.get('token','').encode(),token.encode()):
            return self.send_error(403)
        tab=parse_qs(urlsplit(self.path).query).get('tab',['catalog'])[0]
        try:
            with closing(connect()) as db, db:
                action=data.get('action')
                if action=='login':
                    account=db.execute('SELECT * FROM users WHERE name=?',(data.get('name',''),)).fetchone()
                    if not account or not hmac.compare_digest(digest(data.get('password',''),account['salt']),account['hash']):
                        raise ValueError('Check username and password.')
                    del sessions[sid]
                    sid=secrets.token_urlsafe(32)
                    sessions[sid]=(account['name'],account['role'],secrets.token_urlsafe(32))
                    tab,msg='desk','Signed in.'
                elif action=='logout':
                    del sessions[sid]
                    sid=self.session()
                    tab,msg='catalog','Signed out.'
                elif action=='register' and not user:
                    register(db,data.get('name','').strip(),'Student',data.get('password',''))
                    msg='Account created. Sign in below.'
                else:
                    msg=perform(db,user,role,data)
        except ValueError as err:
            msg=str(err)
        except sqlite3.IntegrityError:
            msg='Duplicate or unavailable record. Check your selection.'
        from urllib.parse import urlencode
        self.send_response(303)
        self.send_header('Location','/?'+urlencode({'tab':tab,'msg':msg}))
        self.send_header('Set-Cookie','sid='+sid+'; HttpOnly; SameSite=Strict; Path=/')
        self.end_headers()


if __name__=='__main__':
    initialize()
    with HTTPServer(('127.0.0.1',8000),Handler) as server:
        print('JECRC Library running at http://127.0.0.1:8000  |  Ctrl+C to stop',flush=True)
        threading.Timer(0.6,webbrowser.open,args=('http://127.0.0.1:8000',)).start()
        server.serve_forever()
