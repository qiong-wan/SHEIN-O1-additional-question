"""Login, env persistence, provider routing and logout checks use temporary credentials."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
import http.cookiejar
from unittest.mock import patch, Mock
import server


def model_reply(status=200):
    return Mock(status_code=status, json=lambda:{'choices':[{'message':{'content':'{"ok":true}'}}]})


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.env=Path(cls.tmp.name)/'DS.env'
        cls.env.write_text('# local settings\nKEEP=yes\n',encoding='utf-8')
        cls.env_patch=patch.dict(os.environ,{'DS_ENV_FILE':str(cls.env)})
        cls.env_patch.start()
        cls.artifact_patch=patch.object(server,'ARTIFACTS',Path(cls.tmp.name)/'artifacts')
        cls.artifact_patch.start()
        cls.app=server.App()
        cls.handler=type('TestHandler',(server.Handler,),{'app':cls.app})
        cls.http=server.ThreadingHTTPServer(('127.0.0.1',0),cls.handler)
        cls.thread=threading.Thread(target=cls.http.serve_forever,daemon=True)
        cls.thread.start()
        cls.url='http://127.0.0.1:'+str(cls.http.server_port)

    @classmethod
    def tearDownClass(cls):
        cls.http.shutdown();cls.http.server_close();cls.thread.join()
        cls.artifact_patch.stop();cls.env_patch.stop();cls.tmp.cleanup()

    def setUp(self):
        self.app.auth_token=None
        self.app.model.persist({})
        self.jar=http.cookiejar.CookieJar()
        self.client=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(self,path,payload=None,client=None,origin=None):
        headers={'Content-Type':'application/json'}
        if origin:headers['Origin']=origin
        req=urllib.request.Request(self.url+path,data=None if payload is None else json.dumps(payload).encode(),headers=headers)
        try:response=(client or self.client).open(req,timeout=10)
        except urllib.error.HTTPError as error:response=error
        with response:
            return response.status,json.loads(response.read()),response.headers

    def test_login_protection_logout_and_secret_removal(self):
        self.assertEqual(self.request('/api/items')[0],401)
        self.assertFalse(self.request('/api/auth/status')[1]['authenticated'])
        with patch.object(server.requests,'post',return_value=model_reply()) as post:
            status,body,headers=self.request('/api/auth/login',{'provider':'deepseek','api_key':'test-secret'})
        self.assertEqual(status,200)
        self.assertIn('HttpOnly',headers['Set-Cookie'])
        self.assertNotIn('test-secret',json.dumps(body))
        self.assertEqual(post.call_args.args[0],'https://api.deepseek.com/v1/chat/completions')
        self.assertEqual(post.call_args.kwargs['json']['model'],'deepseek-flash')
        self.assertIn('API_KEY=test-secret',self.env.read_text())
        self.assertTrue(self.request('/api/auth/status')[1]['authenticated'])
        self.assertEqual(self.request('/api/meta')[0],200)
        self.assertEqual(self.request('/api/meta',client=urllib.request.build_opener())[0],401)
        old_cookie='selection_session='+self.app.auth_token
        self.assertEqual(self.request('/api/auth/logout',{})[0],200)
        self.assertNotIn('API_KEY',self.env.read_text())
        self.assertIn('KEEP=yes',self.env.read_text())
        self.assertNotIn('API_KEY',self.app.model.settings)
        self.assertNotIn('API_KEY',self.app.market_tools.settings)
        req=urllib.request.Request(self.url+'/api/meta',headers={'Cookie':old_cookie})
        with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(req)
        self.assertEqual(error.exception.code,401)
        error.exception.close()

    def test_model_endpoints_require_login_and_return_analysis_contract(self):
        self.assertEqual(self.request('/api/model/run',{})[0],401)
        with patch.object(server.requests,'post',return_value=model_reply()):
            self.request('/api/auth/login',{'provider':'deepseek','api_key':'test-key'})
        status,body,_=self.request('/api/items/H-000004/analysis')
        self.assertEqual(status,200)
        self.assertEqual(body['schema_version'],'rare.analysis.v1')
        self.assertIn('ranking',body);self.assertIn('admission',body)
        self.assertEqual(self.request('/api/model/status')[0],200)
        with patch.object(self.app,'start_model',return_value={'id':'test-job','state':'running','phase':'preparing'}):
            status,body,_=self.request('/api/model/run',{})
        self.assertEqual(status,202)
        self.assertEqual(body['id'],'test-job')
        self.request('/api/auth/logout',{})

    def test_relogin_replaces_old_cookie(self):
        with patch.object(server.requests,'post',return_value=model_reply()):
            self.request('/api/auth/login',{'provider':'deepseek','api_key':'first-test-key'})
            previous=self.app.auth_token
            self.request('/api/auth/login',{'provider':'deepseek','api_key':'second-test-key'})
        self.assertNotEqual(previous,self.app.auth_token)
        self.assertNotIn('first-test-key',self.env.read_text())
        self.assertIn('second-test-key',self.env.read_text())
        self.request('/api/auth/logout',{})

    def test_failed_or_cross_origin_login_does_not_save(self):
        with patch.object(server.requests,'post',return_value=model_reply(401)):
            status,body,_=self.request('/api/auth/login',{'provider':'deepseek','api_key':'invalid-secret'})
        self.assertEqual(status,400)
        self.assertNotIn('invalid-secret',json.dumps(body))
        self.assertNotIn('API_KEY',self.env.read_text())
        self.assertIsNone(self.app.auth_token)
        with patch.object(server.requests,'post') as post:
            self.assertEqual(self.request('/api/auth/login',{'provider':'deepseek','api_key':'test'},origin='https://unrelated.example')[0],403)
        post.assert_not_called()

    def test_other_provider_used_for_validation_and_analysis(self):
        with patch.object(server.requests,'post',return_value=model_reply()) as post:
            status,_,_=self.request('/api/auth/login',{'provider':'other','api_key':'other-secret',
                'base_url':'https://example.test/v1/chat/completions','model':'example-model'})
            self.assertEqual(status,200)
            s=self.app.session(self.app.new('H-000004')['id'])
            self.app.model.complete(s,'Return JSON',{'current_question':'test'},'answer')
        for call in post.call_args_list:
            self.assertEqual(call.args[0],'https://example.test/v1/chat/completions')
            self.assertEqual(call.kwargs['headers']['Authorization'],'Bearer other-secret')
            self.assertEqual(call.kwargs['json']['model'],'example-model')
            self.assertNotIn('thinking',call.kwargs['json'])
        self.assertNotIn('other-secret',json.dumps(s.state))
        with patch.object(server.requests,'post') as search:
            self.app.market_tools.web_search(s,'trend')
        search.assert_not_called()
        self.assertEqual(self.request('/api/auth/logout',{})[0],200)


if __name__=='__main__':
    unittest.main()
