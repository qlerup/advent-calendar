import os
import re
import tempfile
import unittest
from io import BytesIO
from unittest.mock import Mock, patch

storage = tempfile.TemporaryDirectory()
os.environ.update(SECRET_KEY='test-only-'*6, DATA_DIR=storage.name, FJORDHUB_URL='https://hub.example', FJORDHUB_API_KEY='test')
from app import app, db, decrypt, today


class CalendarTest(unittest.TestCase):
    def test_chunked_upload(self):
        from zipfile import ZipFile
        client = app.test_client()
        with client.session_transaction() as sess:
            sess.update(owner='upload-owner',csrf='token')
        edit = client.post('/', data=dict(csrf='token',title='Upload',year='2020')).location
        door = edit+'/1'
        headers = {'X-CSRF-Token':'token','Upload-Length':'6','Upload-Metadata':'filename YS5tcDQ='}
        created = client.post(door+'/uploads',headers=headers)
        self.assertEqual(created.status_code,201)
        url = created.location
        uid = url.rsplit('/',1)[1]

        def send(offset, data):
            return client.post(url, data=data, content_type='application/offset+octet-stream',
                               headers={'X-CSRF-Token':'token','Upload-Offset':str(offset),'X-HTTP-Method-Override':'PATCH'})

        self.assertEqual(send(0,b'abc').status_code,204)
        self.assertEqual(send(0,b'abc').status_code,409)
        self.assertEqual(client.head(url).headers['Upload-Offset'],'3')
        fields = dict(csrf='token',uploaded=uid)
        self.assertEqual(client.post(door,data=fields).status_code,409)
        self.assertEqual(send(3,b'def').status_code,204)
        self.assertEqual(client.post(edit+'/2',data=fields).status_code,409)
        self.assertNotIn(b'a.mp4',client.get(door).data)
        self.assertEqual(client.post(door,data=fields).status_code,302)
        with app.app_context():
            fid = db().execute('SELECT file_id FROM uploads WHERE id=?',(uid,)).fetchone()[0]
        self.assertEqual(client.get(f'{door}/file/{fid}',headers={'Range':'bytes=2-4'}).data,b'cde')
        with client.get(edit+'/download') as response, ZipFile(BytesIO(response.data)) as archive:
            self.assertEqual(archive.read(next(n for n in archive.namelist() if n.endswith('/a.mp4'))),b'abcdef')
        self.assertEqual(client.post(door,data=dict(csrf='token',remove=str(fid))).status_code,302)
        with app.app_context():
            self.assertFalse(db().execute('SELECT 1 FROM upload_parts WHERE upload=?',(uid,)).fetchone())

    def test_scratch_calendar(self):
        client = app.test_client()
        with client.session_transaction() as sess:
            sess.update(owner='scratch-owner',csrf='token')
        edit = client.post('/', data=dict(csrf='token',title='Skrabejul',year='2026',kind='scratch')).location
        cid = edit.rsplit('/',1)[1]
        client.post(edit+'/1',data=dict(csrf='token',body='Skjult hilsen',files=(BytesIO(b'hemmeligt'),'hemmelig.txt')))
        with app.app_context():
            path = '/s/'+decrypt(db().execute('SELECT token FROM calendars WHERE id=?',(cid,)).fetchone()[0])
            fid = db().execute('SELECT id FROM files WHERE calendar=?',(cid,)).fetchone()[0]
            with db():
                db().execute("INSERT INTO guests(id,calendar,initial,expires) VALUES(?,?,0,'9999-12-31')",('scratch-test',cid))
        guest = app.test_client()
        with guest.session_transaction() as sess:
            sess['guest'] = 'scratch-test'
            sess['csrf'] = 'scratch-csrf'
        import base64
        snapshot = base64.b64encode(bytes([24,24]) + bytes(480) + bytes([255])*96).decode()
        from datetime import date
        for day in (date(2026,11,30), date(2026,12,1)):
            with patch('app.today',return_value=day):
                front = guest.get(path).data
                self.assertIn(b'scratch-board',front)
                self.assertNotIn(b'Skjult hilsen',front)
                self.assertNotIn(b'hemmelig.txt',front)
                status = 200 if day.month == 12 else 404
                self.assertEqual(guest.post(path+'/1',data={'csrf':'scratch-csrf','foil':snapshot}).status_code,status)
                self.assertEqual(guest.get(path+'/1').status_code,status)
                self.assertEqual(snapshot.encode() in guest.get(path).data,status == 200)
                self.assertEqual(guest.get(f'{path}/1/file/{fid}').status_code,status)
                self.assertEqual(b'available revealed' in guest.get(path).data,status == 200)
        with app.app_context(), db():
            db().execute("INSERT INTO guests(id,calendar,initial,expires) VALUES(?,?,0,'9999-12-31')",('scratch-other',cid))
        with guest.session_transaction() as sess:
            sess['guest'] = 'scratch-other'
        with patch('app.today',return_value=date(2026,12,1)):
            self.assertNotIn(b'available revealed',guest.get(path).data)
            self.assertNotIn(b'available revealed',client.get(edit+'/preview').data)

    def test_calendar_and_invitation(self):
        client = app.test_client()
        receiver = app.test_client()
        origin = 'https://jul.example'

        def get(c, path):
            return c.get(path, base_url=origin)

        def post(c, path, **data):
            with c.session_transaction(base_url=origin) as sess:
                data['csrf'] = sess['csrf']
            return c.post(path, data=data, base_url=origin)

        with patch('app.requests.get', return_value=Mock(json=lambda:dict(ok=True,role='user',id=1))):
            self.assertEqual(get(client,'/hub-login?token=test').status_code,302)
        edit = post(client,'/',title='Familiejul',year='2020',advent='on').location
        self.assertIn(b'4. advent',get(client,edit).data)
        self.assertNotIn(b'/s/',get(client,edit).data)
        from PIL import Image
        picture = BytesIO()
        Image.new('RGB',(90,60),'darkred').save(picture,'PNG')
        picture.seek(0)
        html = get(client,edit).get_data(as_text=True)
        cover_form = re.search(r'<form\b[^>]*action="' + re.escape(edit+'/cover') + r'"[^>]*>(.*?)</form>', html, re.S)[1]
        token = re.search(r'name="csrf" value="([^"]+)"', cover_form)[1]
        saved = client.post(edit+'/cover', base_url=origin, data={'csrf':token, 'cover':(picture,'forside.png')})
        self.assertEqual(saved.location,edit)
        self.assertEqual(get(client, edit+'/cover').mimetype,'image/webp')
        self.assertEqual(post(client,edit+'/1',body='Overraskelse',link='https://example.com',files=(BytesIO(b'min fil'),'gave.txt')).status_code,302)
        preview = edit+'/preview'
        self.assertIn(preview.encode(),get(client,edit).data)
        self.assertEqual(get(receiver,preview).status_code,404)
        with patch('app.today',return_value=__import__('datetime').date(2020,12,1)):
            all_doors = get(client,preview).get_data(as_text=True)
            for n in range(1,29):
                self.assertIn(f'href="{preview}/{n}?dato=2020-12-24"',all_doors)
            self.assertEqual(get(client,preview+'/28').status_code,200)
        front = get(client,preview+'?dato=2020-12-01').get_data(as_text=True)
        self.assertIn(preview+'/1?dato=2020-12-01',front)
        self.assertNotIn(preview+'/2?dato=',front)
        self.assertIn(edit+'/cover',front)
        self.assertIn(b'Overraskelse',get(client,preview+'/1?dato=2020-12-01').data)
        self.assertEqual(get(client,preview+'/2?dato=2020-12-01').status_code,404)
        login = dict(username='Familien',password='Jul-i-december',expires=today().isoformat())
        invite = post(client,edit+'/invite',**login)
        self.assertEqual(invite.status_code,200)
        username,password = re.findall(r'<strong>([^<]+)</strong>',invite.get_data(as_text=True))
        self.assertEqual((username,password),(login['username'],login['password']))
        self.assertEqual(post(client,edit+'/invite',**login).status_code,409)
        with app.app_context():
            cal = db().execute('SELECT * FROM calendars').fetchone()
            path = '/s/'+decrypt(cal['token'])
            guest = db().execute('SELECT id FROM guests').fetchone()[0]
            fid = db().execute('SELECT id FROM files').fetchone()[0]
        file = f'{path}/1/file/{fid}'
        for url in (path,path+'/1',file,edit,path+'/cover',edit+'/cover'):
            self.assertIn(get(receiver,url).status_code,(403,404))
        share = re.search(r'<input readonly value="([^"]+)">',invite.get_data(as_text=True))[1]
        self.assertEqual(share,origin+path+'/login?bruger='+username)
        self.assertIn(f'value="{username}"',get(receiver,share).get_data(as_text=True))
        first = post(receiver,path+'/login',username=username,password=password).location
        self.assertEqual(get(receiver,file).status_code,403)
        self.assertEqual(post(receiver,first,password='December-gaver!',confirm='December-gaver!').status_code,302)
        self.assertEqual(get(receiver,file).data,b'min fil')
        front = get(receiver,path).get_data(as_text=True)
        self.assertIn('illustrated',front)
        self.assertEqual(front,get(receiver,path).get_data(as_text=True))
        self.assertEqual(get(receiver,path+'/cover').mimetype,'image/webp')
        self.assertIn(b'Overraskelse',get(receiver,path+'/1').data)
        from datetime import date
        from zipfile import ZipFile
        from pypdf import PdfReader

        with patch('app.today', return_value=date(2020,12,23)):
            self.assertEqual(get(receiver,path+'/24?dato=2020-12-24').status_code,404)
            self.assertEqual(get(client,preview+'/download?dato=2020-12-24').mimetype,'application/pdf')
            for route in (path, edit):
                self.assertEqual(get(receiver if route == path else client,route+'/download').status_code,404)
        pdf = get(receiver,path+'/download')
        self.assertEqual(pdf.mimetype,'application/pdf')
        doc = PdfReader(BytesIO(pdf.data))
        self.assertIn('Overraskelse', doc.pages[0].extract_text())
        self.assertEqual(doc.attachments['Låge 01 - gave.txt'],[b'min fil'])

        post(client, edit+'/1', body='En julehilsen', files=[
            (BytesIO(b'videoindhold'),'jul.mp4'), (BytesIO(b'billede'),'jul.jpg'),
            (BytesIO(b'andet billede'),'jul.jpg')])
        self.assertIn(b'<video',get(receiver,path+'/1').data)
        self.assertIn(b'<img',get(client,edit+'/1').data)
        with app.app_context():
            video_id = db().execute('SELECT id FROM files WHERE calendar=? ORDER BY id LIMIT 1 OFFSET 1',(cal['id'],)).fetchone()[0]
        for c, base in ((receiver,path),(client,edit)):
            partial = c.get(f'{base}/1/file/{video_id}', base_url=origin, headers={'Range':'bytes=0-4'})
            self.assertEqual((partial.status_code,partial.data),(206,b'video'))
            with patch('app.today',return_value=date(2020,12,24)):
                download = get(c,base+'/download')
            self.assertEqual(download.mimetype,'application/zip')
            with download, ZipFile(BytesIO(download.data)) as archive:
                self.assertIn('Forside.webp',archive.namelist())
                self.assertEqual(len([n for n in archive.namelist() if n.endswith('/')]),28)
                self.assertEqual(archive.read('Låge 01/jul (2).jpg'),b'andet billede')
                self.assertEqual(archive.read('Låge 01/jul.mp4'),b'videoindhold')
                self.assertIn('En julehilsen',PdfReader(BytesIO(archive.read('Låge 01/Tekst.pdf'))).pages[0].extract_text())
        with patch('app.today',return_value=__import__('datetime').date(2020,11,30)):
            self.assertEqual(get(receiver,file).status_code,404)
        self.assertEqual(post(client,edit+'/invite/'+guest+'/revoke').status_code,302)
        self.assertEqual(get(receiver,file).status_code,403)
        self.assertEqual(get(receiver,path+'/download').status_code,403)
        self.assertEqual(get(receiver,path+'/cover').status_code,403)
        self.assertEqual(post(client,edit+'/cover',remove='1').status_code,302)
        self.assertEqual(get(client,edit+'/cover').status_code,404)
        from pathlib import Path
        raw = (Path(storage.name)/'calendar.sqlite').read_bytes()
        self.assertFalse(raw.startswith(b'SQLite format'))
        self.assertNotIn(b'Overraskelse',raw)
