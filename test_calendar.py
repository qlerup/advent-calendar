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
        self.assertEqual(post(client,edit+'/1',body='Overraskelse',link='https://example.com',files=(BytesIO(b'min fil'),'gave.txt')).status_code,302)
        invite = post(client,edit+'/invite',expires=today().isoformat())
        self.assertEqual(invite.status_code,200)
        username,password = re.findall(r'<strong>([^<]+)</strong>',invite.get_data(as_text=True))
        with app.app_context():
            cal = db().execute('SELECT * FROM calendars').fetchone()
            path = '/s/'+decrypt(cal['token'])
            guest = db().execute('SELECT id FROM guests').fetchone()[0]
            fid = db().execute('SELECT id FROM files').fetchone()[0]
        file = f'{path}/1/file/{fid}'
        for url in (path,path+'/1',file,edit):
            self.assertIn(get(receiver,url).status_code,(403,404))
        get(receiver,path+'/login')
        first = post(receiver,path+'/login',username=username,password=password).location
        self.assertEqual(get(receiver,file).status_code,403)
        self.assertEqual(post(receiver,first,password='December-gaver!',confirm='December-gaver!').status_code,302)
        self.assertEqual(get(receiver,file).data,b'min fil')
        self.assertIn(b'Overraskelse',get(receiver,path+'/1').data)
        with patch('app.today',return_value=__import__('datetime').date(2020,11,30)):
            self.assertEqual(get(receiver,file).status_code,404)
        self.assertEqual(post(client,edit+'/invite/'+guest+'/revoke').status_code,302)
        self.assertEqual(get(receiver,file).status_code,403)
        from pathlib import Path
        raw = (Path(storage.name)/'calendar.sqlite').read_bytes()
        self.assertFalse(raw.startswith(b'SQLite format'))
        self.assertNotIn(b'Overraskelse',raw)
