import unittest
import tempfile
import threading
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler
from unittest.mock import patch
import core
from onvif import Onvif, stream_url

class TestCore(unittest.TestCase):
    def test_default(self):
        self.assertEqual(stream_url(core.DEFAULT_CAMERA), "rtsp://admin:@192.168.1.77:554/0/av0")
    def test_credential_encoding(self):
        self.assertEqual(stream_url({**core.DEFAULT_CAMERA,"password":"a@b:c"}), "rtsp://admin:a%40b%3Ac@192.168.1.77:554/0/av0")
    def test_local_persistence(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(core,"DATA",Path(directory)):
            camera={**core.DEFAULT_CAMERA,"password":"secret"}
            core.save_cameras([camera])
            self.assertNotIn("password",core.load_cameras()[0])
            self.assertNotIn("secret",(Path(directory)/"cameras.json").read_text())
            path=core.media_path("capturas","a/b","jpg")
            self.assertEqual(path.parent,Path(directory)/"capturas")
            self.assertTrue(path.name.endswith(".jpg"))
    def test_onvif_mock(self):
        calls=[]
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                calls.append((self.path,self.rfile.read(int(self.headers["Content-Length"])).decode()))
                payload=b'<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope"><s:Body/></s:Envelope>'
                self.send_response(200); self.send_header("Content-Length",str(len(payload))); self.end_headers()
                self.wfile.write(payload)
            def log_message(self,*args): pass
        server=HTTPServer(("127.0.0.1",0),Handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            client=Onvif({**core.DEFAULT_CAMERA,"host":"127.0.0.1","onvif_port":server.server_port})
            client.move(0.4,0); client.stop(); client.night("AUTO")
            self.assertEqual([x[0] for x in calls],["/onvif/PTZ","/onvif/PTZ","/onvif/Imaging"])
            self.assertIn("ContinuousMove",calls[0][1]); self.assertIn("PT0.5S",calls[0][1])
            self.assertIn("Profile_1",calls[1][1]); self.assertIn("IrCutFilter>AUTO",calls[2][1])
        finally:
            server.shutdown(); server.server_close()
if __name__=="__main__": unittest.main()
