"""Local metadata, discovery, notifications and recordings library."""
import json, sqlite3, threading, time, socket, uuid, urllib.request, urllib.parse, re
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree as ET
from core import DATA, ensure_data

class History:
    def __init__(self,demo=False):
        ensure_data(); self.db=DATA/("eventos_demo.sqlite" if demo else "eventos.sqlite")
        with sqlite3.connect(self.db) as c:
            c.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, ts TEXT, camera TEXT, kind TEXT, info TEXT)")
    def add(self,camera,kind,info=""):
        with sqlite3.connect(self.db) as c:
            c.execute("INSERT INTO events(ts,camera,kind,info) VALUES (?,?,?,?)",(datetime.now().isoformat(timespec="seconds"),camera,kind,info))
    def query(self,date="",camera="",kind=""):
        q="SELECT ts,camera,kind,info FROM events WHERE 1=1";args=[]
        for field,value in (("ts",date),("camera",camera),("kind",kind)):
            if value:q+=f" AND {field} LIKE ?";args.append(value+"%" if field=="ts" else "%"+value+"%")
        with sqlite3.connect(self.db) as c:return c.execute(q+" ORDER BY id DESC LIMIT 1000",args).fetchall()
    def summary(self):
        with sqlite3.connect(self.db) as c:
            return c.execute("SELECT kind,COUNT(*) FROM events WHERE ts LIKE ? GROUP BY kind",(datetime.now().strftime("%Y-%m-%d")+"%",)).fetchall()

def discovery(timeout=4):
    msg=f'''<?xml version="1.0" encoding="UTF-8"?>
<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:a="http://schemas.xmlsoap.org/ws/2004/08/addressing" xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><s:Header><a:MessageID>urn:uuid:{uuid.uuid4()}</a:MessageID><a:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</a:To><a:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</a:Action></s:Header><s:Body><d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></s:Body></s:Envelope>'''.encode()
    found={}
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM,socket.IPPROTO_UDP) as s:
        s.setsockopt(socket.IPPROTO_IP,socket.IP_MULTICAST_TTL,1);s.settimeout(.4)
        s.bind(("",0));s.sendto(msg,("239.255.255.250",3702))
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            try:data,addr=s.recvfrom(65535)
            except socket.timeout:continue
            try:
                root=ET.fromstring(data)
                for node in root.iter():
                    if node.tag.rsplit("}",1)[-1]=="XAddrs":
                        for url in (node.text or "").split():
                            parts=urllib.parse.urlsplit(url)
                            if parts.hostname:found[parts.hostname]=(parts.hostname,parts.port or 80,url)
            except (ET.ParseError,ValueError):pass
    return list(found.values())

def notify(config,text):
    # Tokens stay in memory. Only text is transmitted.
    provider=config.get("provider")
    if provider=="Telegram":
        token=config["token"];chat=config["target"]
        if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+",token):raise ValueError("Token Telegram inválido.")
        url=f"https://api.telegram.org/bot{token}/sendMessage"
        req=urllib.request.Request(url,data=json.dumps({"chat_id":chat,"text":text}).encode(),headers={"Content-Type":"application/json"})
    elif provider=="WhatsApp":
        version=config.get("version","")
        if not re.fullmatch(r"v\d+\.\d+",version) or not config.get("phone_id","").isdigit():raise ValueError("Informe versão Graph e ID válidos.")
        url=f"https://graph.facebook.com/{version}/{config['phone_id']}/messages"
        payload={"messaging_product":"whatsapp","to":config["target"],"type":"text","text":{"body":text}}
        req=urllib.request.Request(url,data=json.dumps(payload).encode(),headers={"Content-Type":"application/json","Authorization":"Bearer "+config["token"]})
    else:raise ValueError("Notificações não configuradas.")
    try:
        with urllib.request.urlopen(req,timeout=10) as r: r.read()
    except Exception:raise RuntimeError("Envio não confirmado. Confira credenciais, permissões e conectividade.") from None

def media_files():
    return sorted([p for p in (DATA/"gravacoes").glob("*") if p.is_file() and p.suffix.lower() in (".mp4",".avi",".mkv")],key=lambda p:p.stat().st_mtime,reverse=True)

def storage_used():
    return sum(p.stat().st_size for p in media_files())

def clean_storage(limit,exclude=()):
    # Never purge files currently recording; caller must explicitly opt in.
    excluded={Path(p).resolve() for p in exclude if p}
    files=media_files();size=sum(p.stat().st_size for p in files);removed=0
    for p in reversed(files):
        if size<=limit:break
        if p.resolve() in excluded:continue
        try:
            n=p.stat().st_size;p.unlink();size-=n;removed+=1
        except OSError:pass
    return removed
