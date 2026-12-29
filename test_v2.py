"""Testes locais de gravação, privacidade, histórico e retenção.
Testa FFmpeg instalado; pula apenas se não houver executável.
"""
import unittest, tempfile, threading, time, shutil, subprocess, io, sys
from pathlib import Path
from unittest.mock import patch
import numpy as np
try:
    import cv2
except ImportError:
    # A gravação com quadros sintéticos não necessita OpenCV.
    import types
    sys.modules["cv2"]=types.ModuleType("cv2")
import core, services, engine

class TestV2(unittest.TestCase):
    def test_mask(self):
        frame=np.full((20,40,3),255,np.uint8)
        result=engine.redact(frame,"Esquerda")
        self.assertEqual(result[:,:10].sum(),0)
        self.assertTrue(np.all(result[:,10:]==255))
        self.assertTrue(np.all(frame==255))
    def test_read_exact(self):
        self.assertEqual(engine.read_exact(io.BytesIO(b"abcd"),4),bytearray(b"abcd"))
        self.assertIsNone(engine.read_exact(io.BytesIO(b"ab"),4))
    def test_history_and_retention(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(core,"DATA",Path(temp)),patch.object(services,"DATA",Path(temp)):
            hist=services.History();hist.add("Cam A","Movimento","evento");hist.add("Cam B","Captura","teste")
            self.assertEqual(len(hist.query(camera="Cam A")),1)
            old=Path(temp)/"gravacoes"/"old.mp4";old.write_bytes(b"1"*100)
            time.sleep(.03)
            recent=Path(temp)/"gravacoes"/"new.mp4";recent.write_bytes(b"2"*100)
            self.assertEqual(services.clean_storage(100,[recent]),1);self.assertFalse(old.exists());self.assertTrue(recent.exists())
    def test_recording_real_ffmpeg(self):
        ff=engine.FFMPEG or shutil.which("ffmpeg")
        if not ff:self.skipTest("FFmpeg indisponível")
        class Synthetic:
            def __init__(self):
                self.stop_event=threading.Event();self.privacy="Nenhuma";self.camera={"name":"Teste"};self.events=[]
            def latest(self):
                f=np.zeros((144,256,3),np.uint8);f[:,:,1]=120
                return 1,f,time.monotonic()
            def emit(self,*a):self.events.append(a)
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/"Usuário"/"gravação.mp4";output.parent.mkdir()
            with patch.object(engine,"FFMPEG",ff),patch.object(engine,"media_path",return_value=output):
                s=Synthetic();rec=engine.Recorder(s);rec.thread.start();time.sleep(1.3);rec.stop();rec.thread.join(15)
                self.assertFalse(rec.thread.is_alive())
                self.assertTrue(output.exists(),s.events);self.assertGreater(output.stat().st_size,1024)
                self.assertTrue(any(x[0]=="saved" for x in s.events),s.events)
                probe=shutil.which("ffprobe")
                if probe:
                    r=subprocess.run([probe,"-v","error","-show_entries","stream=codec_name,width,height","-of","csv=p=0",str(output)],capture_output=True,text=True)
                    self.assertEqual(r.returncode,0);self.assertIn("mpeg4,256,144",r.stdout)
                print("MP4 synthetic:",output.stat().st_size,"bytes")
if __name__=="__main__":unittest.main()
