"""Independent RTSP capture, analysis, and manual recording workers."""
import os, time, threading, subprocess, queue, shutil, uuid
from pathlib import Path
import cv2
import numpy as np
from core import media_path
from onvif import stream_url

try:
    import imageio_ffmpeg
    FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()
except Exception:
    FFMPEG = None
CREATE = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OPEN_LOCK = threading.Lock()

def camera_transport(camera, mode):
    """Transporte validado individualmente para as duas câmeras locais."""
    configured = camera.get("transport")
    if configured in ("tcp", "udp"): return configured
    if camera.get("host") == "192.168.1.76": return "udp"
    if camera.get("host") == "192.168.1.77": return "tcp"
    return "udp" if mode == "UDP experimental" else "tcp"

def redact(frame, privacy):
    if not privacy or privacy=="Nenhuma": return frame
    frame=frame.copy(); w=frame.shape[1]
    if privacy=="Esquerda": frame[:,:w//4]=0
    elif privacy=="Direita": frame[:,3*w//4:]=0
    elif privacy=="Completa": frame[:]=0
    return frame

def read_exact(pipe, n):
    data=bytearray(n); view=memoryview(data)
    while view:
        got=pipe.readinto(view)
        if not got: return None
        view=view[got:]
    return data

class Stream:
    def __init__(self,camera,index,events,mode="Rápido",demo=False):
        self.camera=camera.copy(); self.index=index; self.events=events; self.mode=mode; self.demo=demo
        self.stop_event=threading.Event(); self.lock=threading.Lock()
        self.frame=None; self.seq=0; self.frame_time=0; self.state="Conectando"
        self.motion=False; self.sensitivity=55; self.privacy="Nenhuma"
        self.centroid=None; self.heat=np.zeros((90,160),np.float32); self.motion_since=None
        self.last_motion=0.; self.sent_sustained=False; self.fps=0; self.background_reset=False
        self.process=None; self.capture=None; self.recorder=None; self.use_sub=mode=="Econômico"
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.analysis=threading.Thread(target=self.analyze,daemon=True)
    def emit(self,kind,*args): self.events.put((self,kind,*args))
    def start(self): self.thread.start(); self.analysis.start()
    def status(self,state):
        self.state=state; self.emit("status",state)
    def latest(self):
        with self.lock: return self.seq,self.frame,self.frame_time
    def stop(self):
        self.stop_event.set()
        if self.recorder: self.recorder.stop()
        p=self.process
        if p and p.poll() is None:
            try:p.terminate()
            except OSError:pass
    def join(self,t=5):
        self.thread.join(t); self.analysis.join(1)
        if self.recorder: self.recorder.thread.join(6)
    def feed(self,frame):
        now=time.monotonic()
        with self.lock:
            self.seq+=1; self.frame=frame; self.frame_time=now
    def demo_frame(self):
        t=time.monotonic()
        frame=np.full((360,640,3),(22,30,42),np.uint8)
        for x in range(0,640,40): cv2.line(frame,(x,0),(x,360),(38,48,59),1)
        for y in range(0,360,40): cv2.line(frame,(0,y),(640,y),(38,48,59),1)
        x=int((np.sin(t*1.4)+1)*235)
        cv2.rectangle(frame,(x,140),(x+110,255),(175,205,60),-1)
        cv2.putText(frame,"SIMULACAO - SEM CAMERA",(18,35),cv2.FONT_HERSHEY_SIMPLEX,.65,(230,230,230),2)
        return frame
    def run(self):
        # Prefer the known good camera profile; the low-resolution path is optional.
        transport=camera_transport(self.camera,self.mode)
        # FFmpeg receives the transport per process, independently of other cameras.
        if self.mode=="Compatível":
            options=[("opencv",transport),("ffmpeg",transport)] if FFMPEG else [("opencv",transport)]
        else:
            options=[("ffmpeg",transport),("opencv",transport)] if FFMPEG else [("opencv",transport)]
        self.emit("log",f"RTSP por {transport.upper()} — {self.camera.get('name','Câmera')}")
        while not self.stop_event.is_set():
            worked=False
            for backend,transport in options:
                if self.stop_event.is_set(): break
                self.status("Conectando")
                with self.lock:self.frame=None
                try:
                    if self.demo:
                        self.status("Demonstração")
                        while not self.stop_event.wait(.05): self.feed(self.demo_frame())
                        break
                    worked=self.ffmpeg_capture(transport) if backend=="ffmpeg" else self.opencv_capture(transport)
                    if worked: break
                except Exception:
                    self.emit("log",f"Falha no leitor {backend}; tentando alternativa.")
                finally:
                    self.close_capture()
            if self.stop_event.is_set(): break
            if not worked and self.use_sub:
                self.use_sub=False; self.emit("log","Substream indisponível; tentando stream principal reduzido.")
            self.status("Reconectando" if worked else "Sem sinal")
            if self.recorder: self.recorder.stop()
            if self.stop_event.wait(2): break
        self.close_capture(); self.status("Desconectado")
    def url(self):
        c=self.camera.copy()
        if self.use_sub: c["path"]=c.get("subpath","/0/av1")
        return stream_url(c)
    def ffmpeg_capture(self,transport):
        # Raw frames from a dedicated draining thread; nothing is queued behind the UI.
        w,h=(640,352) if self.mode=="Econômico" else (1280,720)
        cmd=[FFMPEG,"-hide_banner","-loglevel","error","-rtsp_transport",transport]
        if self.mode!="Compatível" and transport=="tcp":
            cmd+=["-fflags","nobuffer","-flags","low_delay","-max_delay","100000","-probesize","300000","-analyzeduration","1000000"]
        # The lamp returns UDP and may require normal buffering to complete negotiation.
        cmd+=["-i",self.url(),"-an","-sn","-vf",f"scale={w}:{h}","-pix_fmt","bgr24",
              "-f","rawvideo","pipe:1"]
        p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,bufsize=0,creationflags=CREATE)
        self.process=p
        # FFmpeg occasionally blocks before its first frame: watchdog closes the pipe.
        def watchdog():
            start=time.monotonic()
            while not self.stop_event.wait(.5) and p.poll() is None:
                _,f,ts=self.latest()
                if (f is None and time.monotonic()-start>12) or (f is not None and time.monotonic()-ts>7):
                    try:p.terminate()
                    except OSError:pass
                    break
        threading.Thread(target=watchdog,daemon=True).start()
        worked=False
        while not self.stop_event.is_set():
            raw=read_exact(p.stdout,w*h*3)
            if raw is None:break
            frame=np.frombuffer(raw,np.uint8).reshape(h,w,3)
            if not worked:self.status("Ao vivo");worked=True
            self.feed(frame)
        return worked
    def opencv_capture(self,transport):
        cap=cv2.VideoCapture()
        self.capture=cap
        params=[cv2.CAP_PROP_OPEN_TIMEOUT_MSEC,5000,cv2.CAP_PROP_READ_TIMEOUT_MSEC,3500]
        # OpenCV's capture options are process-wide; serialize initialization and restore them.
        with OPEN_LOCK:
            previous=os.environ.get("OPENCV_FFMPEG_CAPTURE_OPTIONS")
            os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"]="rtsp_transport;"+transport
            try:
                opened=cap.open(self.url(),cv2.CAP_FFMPEG,params)
            finally:
                if previous is None: os.environ.pop("OPENCV_FFMPEG_CAPTURE_OPTIONS",None)
                else: os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"]=previous
        if not opened: return False
        cap.set(cv2.CAP_PROP_BUFFERSIZE,1)
        worked=False
        while not self.stop_event.is_set():
            ok,frame=cap.read()
            if not ok or frame is None:break
            if not worked:self.status("Ao vivo");worked=True
            self.feed(frame)
        return worked
    def close_capture(self):
        p=self.process
        if p:
            try:
                if p.poll() is None:p.terminate()
                p.wait(timeout=2)
            except Exception:
                try:p.kill();p.wait(timeout=2)
                except Exception:pass
            if p.stdout:p.stdout.close()
            self.process=None
        if self.capture:self.capture.release();self.capture=None
    def analyze(self):
        prev=None; baseline=None; stable_since=None; reported=False; last_seq=-1; window=time.monotonic(); count=0; last_meter=0
        hits=0
        while not self.stop_event.wait(.12):
            seq,frame,ts=self.latest()
            if frame is None or time.monotonic()-ts>2:prev=None; self.centroid=None; continue
            if seq==last_seq:continue
            now=time.monotonic()
            count+=max(0,seq-last_seq) if last_seq>=0 else 0;last_seq=seq
            if now-window>=2:
                self.fps=count/(now-window);count=0;window=now
            if not self.motion:
                baseline=None; stable_since=None; reported=False
                prev=None; self.centroid=None; self.motion_since=None; self.sent_sustained=False; hits=0; continue
            frame=redact(frame,self.privacy)
            small=cv2.resize(frame,(320,180));gray=cv2.GaussianBlur(cv2.cvtColor(small,cv2.COLOR_BGR2GRAY),(9,9),0)
            if baseline is None or self.background_reset:
                baseline=gray.copy(); stable_since=None; reported=False; self.background_reset=False; prev=None
            if prev is not None:
                diff=cv2.absdiff(prev,gray); mask=cv2.threshold(diff,15+int((100-self.sensitivity)*.25),255,cv2.THRESH_BINARY)[1]
                ratio=cv2.countNonZero(mask)/mask.size
                hot=ratio>.003+(100-self.sensitivity)*.0004
                hits=hits+1 if hot else 0
                if hits>=2:
                    m=cv2.moments(mask)
                    self.centroid=(m["m10"]/m["m00"]/320,m["m01"]/m["m00"]/180,now) if m["m00"] else None
                    with self.lock:
                        self.heat *= .999
                        self.heat += cv2.resize(mask,(160,90))/255.
                    if self.motion_since is None:self.motion_since=now
                    if now-self.last_motion>8:
                        self.last_motion=now;self.emit("motion",ratio)
                    if now-self.motion_since>=15 and not self.sent_sustained:
                        self.sent_sustained=True;self.emit("sustained")
                else:
                    self.centroid=None
                    if self.motion_since and not hot:
                        self.motion_since=None;self.sent_sustained=False
                changed=cv2.countNonZero(cv2.threshold(cv2.absdiff(baseline,gray),35,255,cv2.THRESH_BINARY)[1])/gray.size
                if .015 < changed < .35 and not hot:
                    stable_since=stable_since or now
                    if now-stable_since>30 and not reported:
                        self.emit("persistent"); reported=True
                else:
                    stable_since=None
                    if changed<=.015: reported=False
            prev=gray
    def start_record(self):
        if self.recorder and self.recorder.thread.is_alive():return
        self.recorder=Recorder(self); self.recorder.thread.start()
    def stop_record(self):
        if self.recorder:self.recorder.stop()

class Recorder:
    def __init__(self,stream):
        self.stream=stream;self.flag=threading.Event()
        self.thread=threading.Thread(target=self.run,daemon=True);self.target=None
    def stop(self):self.flag.set()
    def run(self):
        s=self.stream; file=None;p=None;writer=None;temp=None;target=None;frames=0;result=False;error=None
        try:
            _,frame,ts=s.latest()
            if frame is None or not FFMPEG:raise RuntimeError("Sem quadro válido ou FFmpeg indisponível. Execute INICIAR.bat.")
            h,w=frame.shape[:2]; target=media_path("gravacoes",s.camera["name"],"mp4");self.target=target
            # Python opens the Unicode path, not OpenCV. FFmpeg emits a fragmented MP4 to the handle.
            file=target.open("wb")
            cmd=[FFMPEG,"-hide_banner","-loglevel","error","-f","rawvideo","-pix_fmt","bgr24","-s",f"{w}x{h}",
                 "-r","15","-i","pipe:0","-an","-c:v","mpeg4","-q:v","4","-movflags","frag_keyframe+empty_moov",
                 "-f","mp4","pipe:1"]
            p=subprocess.Popen(cmd,stdin=subprocess.PIPE,stdout=file,stderr=subprocess.DEVNULL,creationflags=CREATE)
            tick=time.monotonic()
            while not self.flag.is_set() and not s.stop_event.is_set():
                _,frame,ts=s.latest()
                if frame is None or time.monotonic()-ts>5:break
                if frame.shape[:2]!=(h,w):frame=cv2.resize(frame,(w,h))
                frame=redact(frame,s.privacy)
                p.stdin.write(np.ascontiguousarray(frame).tobytes());frames+=1
                if frames==1:s.emit("record",True)
                tick+=1/15
                if tick<time.monotonic()-.5:tick=time.monotonic()
                self.flag.wait(max(0,tick-time.monotonic()))
            p.stdin.close(); result=p.wait(timeout=15)==0 and frames>0
        except Exception as exc:
            error=str(exc) if isinstance(exc,RuntimeError) else "Codificação MP4 não concluída."
        finally:
            if p and p.poll() is None:
                try:p.kill();p.wait(timeout=2)
                except Exception:pass
            if file:file.close()
            s.emit("record",False)
            if target:
                if result and target.exists() and target.stat().st_size>1024:
                    s.emit("saved",str(target));return
                try:target.unlink(missing_ok=True)
                except OSError:pass
            s.emit("log",error or "Gravação não finalizada. Verifique o sinal e o espaço livre.")
