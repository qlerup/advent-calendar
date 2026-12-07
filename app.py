import ipaddress
import hashlib
import hmac
import os
import secrets
import random
import time
from werkzeug.security import generate_password_hash, check_password_hash
import base64
from sqlcipher3 import dbapi2 as sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import requests
from cryptography.fernet import Fernet
from flask import Flask, abort, g, redirect, render_template, request, session, url_for
from flask.sessions import SecureCookieSessionInterface
from io import BytesIO
from PIL import Image, ImageOps
from flask import Response, send_file, stream_with_context
from calendar_export import build_export
from werkzeug.utils import secure_filename

app = Flask(__name__)
key = os.environ['SECRET_KEY']
if len(key) < 32:
    raise RuntimeError("SECRET_KEY skal være mindst 32 tegn")
database_key = hmac.digest(key.encode(), b"database", "sha256").hex()
cipher = Fernet(base64.urlsafe_b64encode(hmac.digest(key.encode(), b'calendar-content', 'sha256')))
app.config.update(SECRET_KEY=key, MAX_CONTENT_LENGTH=64*1024*1024, SESSION_COOKIE_NAME='advent-calendar', SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
root = Path(os.environ.get('DATA_DIR', '/data'))
root.mkdir(parents=True, exist_ok=True)


def db():
    if 'db' not in g:
        g.db = sqlite3.connect(root / 'calendar.sqlite', timeout=20)
        g.db.execute(f"""PRAGMA key = "x'{database_key}'" """)
        g.db.execute('PRAGMA temp_store=MEMORY')
        g.db.execute('PRAGMA foreign_keys=ON')
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(error):
    if 'db' in g:
        g.pop('db').close()


with app.app_context():
    db().executescript('''CREATE TABLE IF NOT EXISTS calendars (id TEXT PRIMARY KEY, owner TEXT, title BLOB, year INTEGER, advent INTEGER, token BLOB, digest TEXT UNIQUE);
    CREATE TABLE IF NOT EXISTS guests (id TEXT PRIMARY KEY, calendar TEXT, username TEXT, password TEXT, initial INTEGER, expires TEXT, attempts INTEGER DEFAULT 0, locked_until INTEGER DEFAULT 0);
    CREATE UNIQUE INDEX IF NOT EXISTS guest_calendar_username ON guests(calendar,username);
    CREATE TABLE IF NOT EXISTS covers (calendar TEXT PRIMARY KEY, image BLOB NOT NULL);
    CREATE TABLE IF NOT EXISTS opened_fields (calendar TEXT, viewer TEXT, number INTEGER,
        PRIMARY KEY(calendar,viewer,number));
    CREATE TABLE IF NOT EXISTS doors (calendar TEXT, number INTEGER, body BLOB, link BLOB, PRIMARY KEY(calendar,number));
    CREATE TABLE IF NOT EXISTS files (id INTEGER PRIMARY KEY, calendar TEXT, number INTEGER, name BLOB, data BLOB);
    CREATE TABLE IF NOT EXISTS uploads (id TEXT PRIMARY KEY, calendar TEXT NOT NULL, number INTEGER NOT NULL,
        owner TEXT NOT NULL, name BLOB NOT NULL, size INTEGER NOT NULL, received INTEGER NOT NULL DEFAULT 0,
        touched INTEGER NOT NULL, file_id INTEGER UNIQUE REFERENCES files(id) ON DELETE CASCADE);
    CREATE INDEX IF NOT EXISTS pending_uploads ON uploads(touched) WHERE file_id IS NULL;
    CREATE TABLE IF NOT EXISTS upload_parts (upload TEXT REFERENCES uploads(id) ON DELETE CASCADE,
        start INTEGER NOT NULL, data BLOB NOT NULL, PRIMARY KEY(upload,start));''')
    with db():
        db().execute('BEGIN IMMEDIATE')
        if 'foil' not in {row['name'] for row in db().execute('PRAGMA table_info(opened_fields)')}:
            db().execute('ALTER TABLE opened_fields ADD COLUMN foil BLOB')
        if 'kind' not in {row['name'] for row in db().execute('PRAGMA table_info(calendars)')}:
            db().execute("ALTER TABLE calendars ADD COLUMN kind TEXT NOT NULL DEFAULT 'doors'")


def encrypt(value):
    return cipher.encrypt(value.encode())


@app.template_filter('read')
def decrypt(value):
    return cipher.decrypt(value).decode() if value else ''


def today():
    return datetime.now(ZoneInfo('Europe/Copenhagen')).date()


def dates(cal):
    days = [date(cal['year'], 12, day) for day in range(1, 25)]
    fourth = days[-1] - timedelta(days=(days[-1].weekday()+1) % 7)
    if cal['advent']:
        days.extend(fourth - timedelta(weeks=n) for n in (3, 2, 1, 0))
    return days


def https_request():
    return request.is_secure or request.headers.get('X-Forwarded-Proto') == 'https'


def local_address():
    host = urlsplit(request.host_url).hostname
    if host == 'localhost':
        return True
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    return addr.is_loopback or any(addr in net for net in LAN_NETWORKS)


LAN_NETWORKS = tuple(ipaddress.ip_network(net) for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','fc00::/7'))


class CalendarSessions(SecureCookieSessionInterface):
    def get_cookie_secure(self, app):
        return https_request() or not local_address()


app.session_interface = CalendarSessions()


@app.before_request
def csrf():
    if request.endpoint != 'health' and not https_request() and not local_address():
        abort(403, 'Brug appens HTTPS-adresse.')
    if request.method == 'POST' and (not session.get('csrf') or not hmac.compare_digest(session['csrf'], request.headers.get('X-CSRF-Token') or request.form.get('csrf',''))):
        abort(403)


@app.after_request
def headers(response):
    response.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob:; media-src 'self' blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
    return response


@app.get('/api/health')
def health():
    return {'ok': True}


@app.get('/hub-login')
def login():
    if urlsplit(os.environ.get('FJORDHUB_URL','')).scheme != 'https':
        abort(503, 'Angiv FjordHubs HTTPS-adresse under installationen.')
    try:
        result = requests.get(os.environ['FJORDHUB_URL'].rstrip('/')+'/api/hub/sso-verify', params={'app_id':'advent-calendar','token':request.args.get('token','')}, headers={'X-Hub-Key':os.environ['FJORDHUB_API_KEY']}, timeout=6, allow_redirects=False)
        result.raise_for_status()
        user = result.json()
    except (ValueError, requests.RequestException):
        abort(403, 'Åbn Advent Calendar fra FjordHub igen.')
    if user.get('ok') is not True or user.get('role') not in ('user','admin') or not user.get('id'):
        abort(403)
    session.clear()
    session.update(owner=hmac.digest(key.encode(), f"owner/{user['id']}".encode(), 'sha256').hex(), role=user['role'], csrf=secrets.token_urlsafe(32))
    session.permanent = True
    return redirect(url_for('home'))


@app.route('/', methods=['GET','POST'])
def home():
    if not session.get('owner'):
        return render_template('page.html', login=True)
    if request.method == 'POST':
        title = request.form.get('title','').strip()
        year = request.form.get('year',type=int)
        if not title or len(title)>160 or not year or not 2000 <= year <= 9999:
            abort(400)
        token, cid = secrets.token_urlsafe(32), secrets.token_hex(16)
        with db():
            kind = request.form.get('kind', 'doors')
            if kind not in ('doors', 'scratch'):
                abort(400, 'Vælg en gyldig kalendertype.')
            db().execute('INSERT INTO calendars(id,owner,title,year,advent,token,digest,kind) VALUES(?,?,?,?,?,?,?,?)',
                         (cid,session['owner'],encrypt(title),year,'advent' in request.form,encrypt(token),hashlib.sha256(token.encode()).hexdigest(),kind))
        return redirect(url_for('edit', cid=cid))
    if session.get('role') == 'admin' and request.args.get('alle') == '1':
        rows = db().execute('SELECT * FROM calendars ORDER BY rowid DESC').fetchall()
        return render_template('page.html', rows=rows, year=today().year, all_calendars=True)
    rows = db().execute('SELECT * FROM calendars WHERE owner=? ORDER BY rowid DESC',(session['owner'],)).fetchall()
    return render_template('page.html',rows=rows, year=today().year)


def owned(cid):
    if session.get('role') == 'admin':
        return db().execute('SELECT * FROM calendars WHERE id=?',(cid,)).fetchone() or abort(404)
    return db().execute('SELECT * FROM calendars WHERE id=? AND owner=?',(cid,session.get('owner'))).fetchone() or abort(404)


def shared(token):
    cal = db().execute('SELECT * FROM calendars WHERE digest=?',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone() or abort(404)

    guest = db().execute('SELECT id FROM guests WHERE id=? AND calendar=? AND expires>=? AND initial=0', (session.get('guest'),cal['id'],today().isoformat())).fetchone()
    if not guest:
        abort(403)
    return cal


@app.get('/edit/<cid>')
def edit(cid, invite_error=None):
    cal = owned(cid)
    return render_template('page.html',cal=cal, days=dates(cal), today=today(), editing=True, invite_error=invite_error, has_cover=has_cover(cid), guests=db().execute('SELECT id,username,expires FROM guests WHERE calendar=?',(cid,)).fetchall(), expiry=max(today(),date(cal['year'],12,31)))


def has_cover(cid):
    return db().execute('SELECT 1 FROM covers WHERE calendar=?', (cid,)).fetchone() is not None


@app.post('/edit/<cid>/cover')
def update_cover(cid):
    owned(cid)
    if request.form.get('remove'):
        with db():
            db().execute('DELETE FROM covers WHERE calendar=?', (cid,))
    else:
        upload = request.files.get('cover')
        if not upload:
            abort(400, 'Vælg et forsidebillede.')
        try:
            with Image.open(upload.stream, formats=('JPEG', 'PNG', 'WEBP')) as image:
                if image.width * image.height > 32_000_000:
                    abort(400, 'Vælg et billede på højst 32 megapixel.')
                image.thumbnail((2200, 2200))
                output = BytesIO()
                ImageOps.exif_transpose(image).convert('RGBA').save(output, 'WEBP', quality=88)
        except (OSError, ValueError, Image.DecompressionBombError):
            abort(400, 'Vælg et gyldigt JPG-, PNG- eller WebP-billede.')
        with db():
            db().execute('INSERT OR REPLACE INTO covers VALUES(?,?)', (cid, cipher.encrypt(output.getvalue())))
    return redirect(url_for('edit', cid=cid))


def cover_image(cal):
    row = db().execute('SELECT image FROM covers WHERE calendar=?', (cal['id'],)).fetchone() or abort(404)
    return send_file(BytesIO(cipher.decrypt(row['image'])), mimetype='image/webp')


@app.get('/edit/<cid>/cover')
def owner_cover(cid):
    return cover_image(owned(cid))


@app.get('/s/<token>/cover')
def guest_cover(token):
    return cover_image(shared(token))


@app.get('/s/<token>')
def view(token):
    return calendar_front(shared(token), today(), token)


def preview_date(cal):
    value = request.args.get('dato')
    if not value:
        return max(dates(cal))
    try:
        return date.fromisoformat(value)
    except ValueError:
        abort(400, 'Vælg en gyldig testdato.')


@app.get('/edit/<cid>/preview')
def preview(cid):
    cal = owned(cid)
    return calendar_front(cal, preview_date(cal))


def calendar_front(cal, day, token=None):
    order = list(range(1, 25))
    random.Random(cal['id']).shuffle(order)
    viewer = 'guest/' + session['guest'] if token else 'preview/' + session['owner']
    opened = {row['number']: base64.b64encode(row['foil']).decode('ascii') if row['foil'] else ''
              for row in db().execute('SELECT number,foil FROM opened_fields WHERE calendar=? AND viewer=?',
                                      (cal['id'],viewer))}
    return render_template('page.html',cal=cal,days=dates(cal),today=day,token=token,preview=token is None,
                           order=order, opened=opened, has_cover=has_cover(cal['id']))


def check_day(cal,num,as_of=None):
    days = dates(cal)
    if not 1 <= num <= len(days) or (as_of is not None and as_of < days[num-1]):
        abort(404)


CHUNK_SIZE = 2 * 1024 * 1024


@app.post('/edit/<cid>/<int:num>/uploads')
def start_upload(cid, num):
    check_day(owned(cid), num)
    size = request.headers.get('Upload-Length', type=int)
    if size is None or not 0 <= size <= 2**63 - 1:
        abort(400)
    try:
        metadata = dict(item.split(' ', 1) for item in request.headers.get('Upload-Metadata','').split(','))
        name = base64.b64decode(metadata['filename'], validate=True).decode('utf8')
    except (ValueError, KeyError):
        abort(400)
    if not name or len(name) > 1024:
        abort(400)
    uid = secrets.token_hex(16)
    now = int(time.time())
    with db():
        db().execute('DELETE FROM uploads WHERE file_id IS NULL AND touched<?', (now - 7*86400,))
        db().execute('INSERT INTO uploads(id,calendar,number,owner,name,size,touched) VALUES(?,?,?,?,?,?,?)',
                     (uid,cid,num,session['owner'],encrypt(name),size,now))
    return '', 201, {'Location':url_for('upload_part',cid=cid,num=num,uid=uid),'Tus-Resumable':'1.0.0'}


@app.route('/edit/<cid>/<int:num>/uploads/<uid>', methods=['HEAD','POST'])
def upload_part(cid, num, uid):
    check_day(owned(cid), num)
    writing = request.method == 'POST'
    if writing:
        if request.headers.get('X-HTTP-Method-Override') != 'PATCH' or request.mimetype != 'application/offset+octet-stream':
            abort(400)
        data = request.stream.read(CHUNK_SIZE+1)
        if len(data) > CHUNK_SIZE:
            abort(413)
    with db():
        if writing:
            db().execute('BEGIN IMMEDIATE')
        row = db().execute('SELECT size,received FROM uploads WHERE id=? AND calendar=? AND number=? AND owner=? AND file_id IS NULL',
                           (uid,cid,num,session['owner'])).fetchone() or abort(404)
        offset = row['received']
        if writing:
            if request.headers.get('Upload-Offset',type=int) != offset:
                abort(409)
            if offset + len(data) > row['size']:
                abort(400)
            if data:
                db().execute('INSERT INTO upload_parts VALUES(?,?,?)',(uid,offset,cipher.encrypt(data)))
                offset += len(data)
            db().execute('UPDATE uploads SET received=?, touched=? WHERE id=?',(offset,int(time.time()),uid))
    return '', 204 if writing else 200, {'Upload-Offset':str(offset),'Upload-Length':str(row['size']),'Tus-Resumable':'1.0.0'}


@app.route('/edit/<cid>/<int:num>',methods=['GET','POST'])
def edit_door(cid,num):
    cal = owned(cid)
    check_day(cal,num)
    if request.method == 'POST':
        link = request.form.get('link','').strip()
        if link and (urlsplit(link).scheme not in ('https','http') or not urlsplit(link).netloc):
            abort(400,'Angiv et fuldt http- eller https-link.')
        with db():
            db().execute('INSERT OR REPLACE INTO doors VALUES(?,?,?,?)',(cid,num,encrypt(request.form.get('body','')),encrypt(link)))
            for uid in request.form.getlist('uploaded'):
                upload = db().execute('SELECT name FROM uploads WHERE id=? AND calendar=? AND number=? AND owner=? AND file_id IS NULL AND received=size',
                                      (uid,cid,num,session['owner'])).fetchone() or abort(409,'Filen er ikke klar til at blive gemt.')
                fid = db().execute('INSERT INTO files(calendar,number,name) VALUES(?,?,?)',(cid,num,upload['name'])).lastrowid
                db().execute('UPDATE uploads SET file_id=? WHERE id=?',(fid,uid))
            for f in request.files.getlist('files'):
                if f.filename:
                    db().execute('INSERT INTO files(calendar,number,name,data) VALUES(?,?,?,?)',(cid,num,encrypt(f.filename),cipher.encrypt(f.read())))
            for fid in request.form.getlist('remove'):
                db().execute('DELETE FROM files WHERE id=? AND calendar=? AND number=?',(fid,cid,num))
        return redirect(url_for('edit',cid=cid))
    return door_page(cal,num,True,None)


@app.route('/s/<token>/<int:num>', methods=['GET','POST'])
def open_door(token,num):
    cal = shared(token)
    check_day(cal,num,today())
    return door_page(cal,num,False,token)


@app.route('/edit/<cid>/preview/<int:num>', methods=['GET','POST'])
def preview_door(cid,num):
    cal = owned(cid)
    day = preview_date(cal)
    check_day(cal,num,day)
    return door_page(cal,num,False,None,day)


def door_page(cal,num,editing,token,preview_day=None):
    args = (cal['id'],num)
    door = db().execute('SELECT * FROM doors WHERE calendar=? AND number=?',args).fetchone()
    files = db().execute('SELECT id,name FROM files WHERE calendar=? AND number=?',args).fetchall()
    if not editing and request.method in ('GET','POST') and 'prefetch' not in request.headers.get('Sec-Purpose',''):
        viewer = 'guest/' + session['guest'] if token else 'preview/' + session['owner']
        foil = None
        if request.method == 'POST':
            encoded = request.form.get('foil','')
            if cal['kind'] != 'scratch' or len(encoded) > 13336:
                abort(400)
            try:
                foil = base64.b64decode(encoded, validate=True)
            except ValueError:
                abort(400)
            if len(foil) < 2 or not all(24 <= size <= 100 for size in foil[:2]) or len(foil) != 2 + foil[0]*foil[1]:
                abort(400)
        with db():
            db().execute('''INSERT INTO opened_fields(calendar,viewer,number,foil) VALUES(?,?,?,?)
                            ON CONFLICT(calendar,viewer,number) DO UPDATE SET foil=excluded.foil
                            WHERE opened_fields.foil IS NULL AND excluded.foil IS NOT NULL''',(cal['id'],viewer,num,foil))
    return render_template('page.html',cal=cal,num=num,door=door,files=files,editing=editing,token=token,
                           preview=preview_day is not None,today=preview_day)


@app.get('/s/<token>/<int:num>/file/<int:fid>')
def file(token,num,fid):
    cal = shared(token)
    check_day(cal,num,today())
    return serve_file(cal,num,fid)


@app.get('/edit/<cid>/<int:num>/file/<int:fid>')
def editor_file(cid,num,fid):
    cal = owned(cid)
    check_day(cal,num)
    return serve_file(cal,num,fid)


def serve_file(cal,num,fid):
    row = db().execute('SELECT name,data FROM files WHERE calendar=? AND number=? AND id=?',
                       (cal['id'],num,fid)).fetchone() or abort(404)
    name = decrypt(row['name'])
    mime = media(name)
    if row['data'] is None:
        upload = db().execute('SELECT id,size FROM uploads WHERE file_id=?',(fid,)).fetchone() or abort(404)
        size = upload['size']
        start, stop = 0, size
        partial = False
        if request.headers.get('Range') and size:
            ranges = request.range
            bounds = ranges.range_for_length(size) if ranges else None
            if bounds is None:
                return '', 416, {'Content-Range':f'bytes */{size}'}
            start, stop = bounds
            partial = True
        response = Response(stream_with_context(file_parts(upload['id'],start,stop)), status=206 if partial else 200,
                            mimetype=mime or 'application/octet-stream')
        response.content_length = stop - start
        response.headers['Accept-Ranges'] = 'bytes'
        response.headers.set('Content-Disposition','inline' if mime else 'attachment',filename=secure_filename(name) or 'fil')
        if partial:
            response.headers['Content-Range'] = f'bytes {start}-{stop-1}/{size}'
        return response
    return send_file(BytesIO(cipher.decrypt(row['data'])), mimetype=mime or 'application/octet-stream',
                     download_name=secure_filename(name) or 'fil', as_attachment=not mime, conditional=True)


def file_parts(uid, start, stop):
    # Include the part containing start when a video player seeks mid-part.
    for offset, data in db().execute("""SELECT start,data FROM upload_parts WHERE upload=? AND start>=
            (SELECT MAX(start) FROM upload_parts WHERE upload=? AND start<=?) AND start<? ORDER BY start""",
            (uid,uid,start,stop)):
        yield cipher.decrypt(data)[max(0,start-offset):stop-offset]


@app.get('/edit/<cid>/download')
def owner_download(cid):
    return download_calendar(owned(cid))


@app.get('/s/<token>/download')
def guest_download(token):
    return download_calendar(shared(token))


@app.get('/edit/<cid>/preview/download')
def preview_download(cid):
    cal = owned(cid)
    return download_calendar(cal, preview_date(cal))


def download_calendar(cal, preview_day=None):
    days = dates(cal)
    if (preview_day or today()) < max(days):
        abort(404)
    conn = db()
    conn.execute('BEGIN')
    doors = {row['number']: row for row in conn.execute('SELECT * FROM doors WHERE calendar=?', (cal['id'],))}
    entries = []
    for num, day in enumerate(days, 1):
        door = doors.get(num)
        files = [(f['id'], decrypt(f['name'])) for f in conn.execute(
            'SELECT id,name FROM files WHERE calendar=? AND number=? ORDER BY id', (cal['id'],num))]
        entries.append((num, day, decrypt(door['body']) if door else '', decrypt(door['link']) if door else '', files))

    def read_file(fid):
        upload = conn.execute('SELECT id,size FROM uploads WHERE file_id=?',(fid,)).fetchone()
        if upload:
            yield from file_parts(upload['id'],0,upload['size'])
        else:
            yield cipher.decrypt(conn.execute('SELECT data FROM files WHERE id=? AND calendar=?',
                                              (fid, cal['id'])).fetchone()['data'])

    title = decrypt(cal['title'])
    cover = conn.execute('SELECT image FROM covers WHERE calendar=?', (cal['id'],)).fetchone()
    stream, extension, mime = build_export(title, entries, media, read_file,
                                           cipher.decrypt(cover['image']) if cover else None)
    return send_file(stream, as_attachment=True, mimetype=mime,
                     download_name=f"{secure_filename(title) or 'Kalender'}-{cal['year']}.{extension}")


@app.template_filter('media')
def media(name):
    return {'.png':'image/png','.jpg':'image/jpeg','.jpeg':'image/jpeg','.webp':'image/webp','.gif':'image/gif','.avif':'image/avif','.mov':'video/quicktime','.m4v':'video/mp4','.ogv':'video/ogg','.mp4':'video/mp4','.webm':'video/webm'}.get(Path(name).suffix.lower(),'')


@app.post('/edit/<cid>/invite')
def invite(cid):
    cal = owned(cid)
    try:
        expires = date.fromisoformat(request.form.get('expires',''))
    except ValueError:
        abort(400)
    if expires < today():
        abort(400,'Vælg en udløbsdato fra i dag.')
    username = request.form.get('username','').strip()
    password = request.form.get('password','')
    if not 1 <= len(username) <= 128 or not username.isprintable():
        return edit(cid,'Vælg et brugernavn på 1–128 tegn.'), 400
    if not 12 <= len(password) <= 128:
        return edit(cid,'Vælg en startkode på 12–128 tegn.'), 400
    with db():
        created = db().execute('''INSERT INTO guests(id,calendar,username,password,initial,expires) VALUES(?,?,?,?,1,?)
                                  ON CONFLICT(calendar,username) DO NOTHING''',
                               (secrets.token_hex(16),cid,username,generate_password_hash(password),expires.isoformat()))
        if not created.rowcount:
            return edit(cid,'Brugernavnet er allerede i brug på denne kalender. Vælg et andet.'), 409
    return render_template('page.html',credentials=True,cal=cal,username=username,password=password,expires=expires,share=url_for('guest_login',token=decrypt(cal['token']),bruger=username,_external=True,_scheme='https' if https_request() else 'http'))


@app.post('/edit/<cid>/invite/<gid>/revoke')
def revoke(cid,gid):
    owned(cid)
    with db():
        db().execute('DELETE FROM guests WHERE id=? AND calendar=?',(gid,cid))
        db().execute('DELETE FROM opened_fields WHERE calendar=? AND viewer=?',(cid,'guest/'+gid))
    return redirect(url_for('edit',cid=cid))


@app.route('/s/<token>/login',methods=['GET','POST'])
def guest_login(token):
    cal = db().execute('SELECT id FROM calendars WHERE digest=?',(hashlib.sha256(token.encode()).hexdigest(),)).fetchone() or abort(404)
    session.setdefault('csrf',secrets.token_urlsafe(32))
    error = ''
    if request.method == 'POST':
        with db():
            db().execute('BEGIN IMMEDIATE')
            guest = db().execute('SELECT * FROM guests WHERE calendar=? AND username=? AND expires>=?',(cal['id'],request.form.get('username','').strip(),today().isoformat())).fetchone()
            password = request.form.get('password','')
            if guest and guest['locked_until'] <= time.time() and len(password)<=128 and check_password_hash(guest['password'],password):
                db().execute('UPDATE guests SET attempts=0,locked_until=0 WHERE id=?',(guest['id'],))
                session.clear()
                session.update(csrf=secrets.token_urlsafe(32))
                session.permanent = True
                if guest['initial']:
                    session['pending'] = guest['id']
                    return redirect(url_for('first_password',token=token))
                session['guest'] = guest['id']
                return redirect(url_for('view',token=token))
            if guest and guest['locked_until'] <= time.time():
                attempts = guest['attempts']+1
                db().execute('UPDATE guests SET attempts=?,locked_until=? WHERE id=?',(attempts%5,int(time.time())+600 if attempts>=5 else 0,guest['id']))
            error = 'Login mislykkedes. Kontrollér oplysningerne, eller prøv igen senere.'
    return render_template('page.html',guest_login=True,error=error,username=request.form.get('username',request.args.get('bruger','')))


@app.route('/s/<token>/ny-adgangskode',methods=['GET','POST'])
def first_password(token):
    guest = db().execute('SELECT g.* FROM guests g JOIN calendars c ON c.id=g.calendar WHERE c.digest=? AND g.id=? AND g.initial=1 AND g.expires>=?',(hashlib.sha256(token.encode()).hexdigest(),session.get('pending'),today().isoformat())).fetchone() or abort(403)
    error = ''
    if request.method == 'POST':
        password = request.form.get('password','')
        if not 12 <= len(password) <= 128 or password != request.form.get('confirm') or check_password_hash(guest['password'],password):
            error = 'Vælg en ny adgangskode på 12–128 tegn, og gentag den i begge felter.'
        else:
            with db():
                changed = db().execute('UPDATE guests SET password=?,initial=0 WHERE id=? AND initial=1',(generate_password_hash(password),guest['id'])).rowcount
                if not changed:
                    abort(403)
            session['guest'] = session.pop('pending')
            return redirect(url_for('view',token=token))
    return render_template('page.html',first_password=True,error=error)
