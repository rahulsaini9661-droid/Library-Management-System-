"""Standalone Streamlit practical. Every browser session gets its own demo database."""
import csv
import hashlib
import hmac
import io
import secrets
import sqlite3
from datetime import date, timedelta

import streamlit as st

today = date.today

def digest(password, salt):
    return hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 180000).hex()


def add_user(db, name, role, password):
    salt = secrets.token_hex(16)
    db.execute('INSERT INTO users VALUES(?,?,?,?)', (name, role, salt, digest(password, salt)))


def initialize(db):
    with db:
        db.executescript("CREATE TABLE IF NOT EXISTS users(name TEXT PRIMARY KEY,role TEXT NOT NULL,salt TEXT NOT NULL,hash TEXT NOT NULL);\nCREATE TABLE IF NOT EXISTS books(id INTEGER PRIMARY KEY,title TEXT NOT NULL,author TEXT NOT NULL,subject TEXT NOT NULL);\nCREATE TABLE IF NOT EXISTS copies(id INTEGER PRIMARY KEY,book INTEGER NOT NULL REFERENCES books,shelf TEXT NOT NULL,source TEXT DEFAULT 'Opening stock');\nCREATE TABLE IF NOT EXISTS loans(id INTEGER PRIMARY KEY,copy INTEGER NOT NULL REFERENCES copies,member TEXT NOT NULL REFERENCES users,issued TEXT DEFAULT CURRENT_DATE,due TEXT NOT NULL,returned TEXT,renewed INTEGER DEFAULT 0,fine INTEGER DEFAULT 0,paid INTEGER DEFAULT 0);\nCREATE UNIQUE INDEX IF NOT EXISTS one_open_loan ON loans(copy) WHERE returned IS NULL;\nCREATE TABLE IF NOT EXISTS holds(id INTEGER PRIMARY KEY AUTOINCREMENT,book INTEGER NOT NULL REFERENCES books,member TEXT NOT NULL REFERENCES users, UNIQUE(book,member));\nCREATE TABLE IF NOT EXISTS activity(id INTEGER PRIMARY KEY,stamp TEXT DEFAULT CURRENT_TIMESTAMP,actor TEXT,member TEXT,event TEXT);\nCREATE TABLE IF NOT EXISTS policy(key TEXT PRIMARY KEY,value INTEGER NOT NULL);\nINSERT OR IGNORE INTO policy VALUES ('daily',2),('days',14);\n")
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


LEDGER = """SELECT l.id,b.title,c.id,l.member,l.due,coalesce(l.returned,'On loan'),
    l.fine,l.paid FROM loans l JOIN copies c ON l.copy=c.id JOIN books b ON c.book=b.id"""
HEAD = ['Loan','Title','Copy','Member','Due','Return','Fine ₹','Paid ₹']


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



st.set_page_config(page_title="JECRC Library", layout="wide")
if "db" not in st.session_state:
    database = sqlite3.connect(":memory:", check_same_thread=False)
    database.row_factory = sqlite3.Row
    database.execute("PRAGMA foreign_keys=ON")
    initialize(database)
    st.session_state.db = database
db = st.session_state.db
user, role = st.session_state.get("identity", ("", ""))
staff = role in ("Admin", "Librarian")
st.title("JECRC Library Management System")
st.caption("Practical demo · Each browser session has its own sample library. Refreshing can reset your records.")
if "notice" in st.session_state:
    st.success(st.session_state.pop("notice"))


def done(message):
    st.session_state.notice = message
    st.rerun()


def act(action, **fields):
    try:
        with db:
            message = perform(db, user, role, dict(action=action, **{k:str(v) for k,v in fields.items()}))
    except (sqlite3.IntegrityError, ValueError) as err:
        st.error(str(err))
    else:
        done(message)


def grid(sql, args=(), headers=None):
    cursor = db.execute(sql, args)
    names = headers or [item[0] for item in cursor.description]
    rows = [dict(zip(names, row)) for row in cursor]
    if rows:
        st.dataframe(rows, hide_index=True)
    else:
        st.caption("No records yet.")


def pick(label, sql, key):
    choices = dict(db.execute(sql))
    return st.selectbox(label, list(choices), format_func=choices.get, key=key)


if not user:
    st.sidebar.header("Demo sign-in")
    st.sidebar.caption("Accounts: admin, librarian, student, faculty. Password: Library@123")
    with st.sidebar.form("login"):
        name = st.text_input("Username")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Sign in"):
            row = db.execute("SELECT * FROM users WHERE name=?", (name.strip(),)).fetchone()
            if row and hmac.compare_digest(digest(password,row["salt"]),row["hash"]):
                st.session_state.identity = (row["name"],row["role"])
                done("Signed in.")
            st.error("Check username and password.")
    with st.expander("Register student"):
        with st.form("register"):
            name=st.text_input("Choose username")
            password=st.text_input("Choose password",type="password")
            if st.form_submit_button("Register"):
                try:
                    with db:
                        register(db,name.strip(),"Student",password)
                except (ValueError,sqlite3.IntegrityError) as err:
                    st.error(str(err))
                else:
                    done("Registered. Sign in to continue.")
else:
    st.sidebar.write(f"{user} · {role}")
    if st.sidebar.button("Sign out"):
        del st.session_state.identity
        done("Signed out.")

sections=["Catalogue"]
if user:
    sections.append("Circulation" if staff else "My account")
if staff:
    sections.extend(["Inventory","Reports"])
if role=="Admin":
    sections.append("Administration")
section=st.sidebar.radio("Open section",sections)
st.header(section)
if section=="Catalogue":
    search=st.text_input("Search title, author or subject")
    grid("""SELECT b.title AS Title,b.author AS Author,b.subject AS Subject,c.id AS Copy,c.shelf AS Shelf,
    CASE WHEN l.id IS NULL THEN 'On shelf' ELSE 'On loan' END AS Availability FROM books b
    JOIN copies c ON c.book=b.id LEFT JOIN loans l ON c.id=l.copy AND l.returned IS NULL
    WHERE (b.title || ' ' || b.author || ' ' || b.subject) LIKE ? ORDER BY b.title""",('%'+search+'%',))
elif section in ("Circulation","My account"):
    if staff:
        member=pick("Borrower","SELECT name,name FROM users WHERE role IN ('Faculty','Student')","member")
        copy=pick("Available copy","SELECT c.id,b.title || ' · copy ' || c.id FROM copies c JOIN books b ON b.id=c.book WHERE c.id NOT IN (SELECT copy FROM loans WHERE returned IS NULL)","copy")
        if st.button("Issue copy",disabled=copy is None):
            act("issue",member=member,copy=copy)
    else:
        st.write(f"Library card · {user} · {role}")
    condition,args=("",()) if staff else (" WHERE l.member=?",(user,))
    grid(LEDGER+condition,args,HEAD)
    loans=dict(db.execute("SELECT l.id,b.title || ' · ' || l.member FROM loans l JOIN copies c ON c.id=l.copy JOIN books b ON b.id=c.book WHERE returned IS NULL"+("" if staff else " AND l.member=?"),args))
    if loans:
        loan=st.selectbox("Active loan",list(loans),format_func=loans.get)
        if st.button("Renew loan"):
            act("renew",id=loan)
        if staff and st.button("Return copy"):
            act("return",id=loan)
    if staff:
        balance=pick("Unpaid fine","SELECT id,member || ' · ₹' || (fine-paid) FROM loans WHERE fine>paid","fine")
        if st.button("Record full cash payment",disabled=balance is None):
            act("pay",id=balance)
    else:
        book=pick("Reserve a title","SELECT id,title FROM books","reserve")
        if st.button("Join queue"):
            act("hold",book=book)
    st.subheader("Reservations")
    tickets=dict(db.execute("SELECT h.id,b.title || ' · ' || h.member FROM holds h JOIN books b ON b.id=h.book"+("" if staff else " WHERE h.member=?")+" ORDER BY h.id",args))
    if tickets:
        ticket=st.selectbox("Queue tickets",list(tickets),format_func=tickets.get)
        if st.button("Cancel reservation"):
            act("cancel",id=ticket)
    else:
        st.caption("Queue is empty.")
    st.subheader("Activity")
    grid("SELECT stamp,member,event FROM activity"+("" if staff else " WHERE member=?")+" ORDER BY id DESC",args)
elif section=="Inventory":
    with st.form("new_title"):
        fields={k:st.text_input(k.title()) for k in ("title","author","subject","shelf")}
        if st.form_submit_button("Add title and first copy"):
            act("book",**fields)
    with st.form("receive"):
        book=pick("Existing title","SELECT id,title FROM books","receive_title")
        shelf=st.text_input("Copy shelf")
        source=st.text_input("Vendor or donor")
        if st.form_submit_button("Receive copy"):
            act("copy",book=book,shelf=shelf,source=source)
elif section=="Reports":
    grid("""SELECT count(*) AS Loans, count(CASE WHEN returned IS NULL THEN 1 END) AS Active,
    coalesce(sum(fine-paid),0) AS Outstanding, coalesce(sum(paid),0) AS Collected FROM loans""")
    grid(LEDGER,headers=HEAD)
    output=io.StringIO()
    writer=csv.writer(output)
    writer.writerow(HEAD)
    for row in db.execute(LEDGER):
        writer.writerow([("'"+v if isinstance(v,str) and v.startswith(('=','+','-','@')) else v) for v in row])
    st.download_button("Download circulation CSV",output.getvalue().encode("utf-8-sig"),"circulation.csv","text/csv")
elif section=="Administration":
    policy=dict(db.execute("SELECT key,value FROM policy"))
    with st.form("policy"):
        days=st.number_input("Loan days",1,365,policy["days"])
        daily=st.number_input("Daily fine (₹)",1,365,policy["daily"])
        if st.form_submit_button("Save policy"):
            act("policy",days=days,daily=daily)
    with st.form("create"):
        name=st.text_input("Account name")
        password=st.text_input("New password",type="password")
        target=st.selectbox("Role",["Student","Faculty","Librarian","Admin"])
        if st.form_submit_button("Create account"):
            act("account",name=name,password=password,role=target)
    grid("SELECT name,role FROM users")
    grid("SELECT stamp,actor,event FROM activity ORDER BY id DESC")
