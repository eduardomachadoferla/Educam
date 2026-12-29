"""Cliente ONVIF para a câmera local, usando apenas a biblioteca padrão."""
import base64
import hashlib
import os
import urllib.request
import urllib.error
from datetime import datetime, timezone
from xml.sax.saxutils import escape
from xml.etree import ElementTree as ET
from urllib.parse import urlsplit, urlunsplit, quote

DEVICE = "http://www.onvif.org/ver10/device/wsdl"
MEDIA = "http://www.onvif.org/ver10/media/wsdl"
PTZ = "http://www.onvif.org/ver20/ptz/wsdl"
IMAGING = "http://www.onvif.org/ver20/imaging/wsdl"
SCHEMA = "http://www.onvif.org/ver10/schema"
SOAP = "http://www.w3.org/2003/05/soap-envelope"

def stream_url(camera):
    host = camera["host"].strip()
    if ":" in host and not host.startswith("["):
        host = "[" + host + "]"
    user = camera.get("user", "")
    password = camera.get("password", "")
    auth = quote(user, safe="") + ":" + quote(password, safe="") + "@" if user else ""
    path = "/" + camera.get("path", "/0/av0").lstrip("/")
    return urlunsplit(("rtsp", f"{auth}{host}:{camera.get('port', 554)}", path, "", ""))

def first_text(root, name):
    for item in root.iter():
        if item.tag.rsplit("}", 1)[-1] == name:
            return item.text or ""
    return ""

class Onvif:
    def __init__(self, camera):
        host = camera["host"].strip()
        if ":" in host and not host.startswith("["):
            host = "[" + host + "]"
        self.base = f"http://{host}:{camera.get('onvif_port', 80)}"
        self.user = camera.get("user", "")
        self.password = camera.get("password", "")
        self.profile = camera.get("profile", "Profile_1")
        self.source = "VideoSource_1"

    def call(self, service, ns, body):
        # A senha, quando configurada, é usada no cabeçalho WS-Security.
        header = ""
        if self.user and self.password:
            nonce = os.urandom(20)
            created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + self.password.encode()).digest()).decode()
            sec = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
            util = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
            profile = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0"
            msg = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0"
            header = (f'<s:Header><wsse:Security xmlns:wsse="{sec}" xmlns:wsu="{util}">'
                      f'<wsse:UsernameToken><wsse:Username>{escape(self.user)}</wsse:Username>'
                      f'<wsse:Password Type="{profile}#PasswordDigest">{digest}</wsse:Password>'
                      f'<wsse:Nonce EncodingType="{msg}#Base64Binary">{base64.b64encode(nonce).decode()}</wsse:Nonce>'
                      f'<wsu:Created>{created}</wsu:Created></wsse:UsernameToken></wsse:Security></s:Header>')
        data = (f'<s:Envelope xmlns:s="{SOAP}" xmlns:tt="{SCHEMA}" xmlns:m="{ns}">'
                f'{header}<s:Body>{body}</s:Body></s:Envelope>').encode()
        req = urllib.request.Request(self.base + "/onvif/" + service, data=data,
                                     headers={"Content-Type": "application/soap+xml; charset=utf-8"}, method="POST")
        try:
            manager = urllib.request.HTTPPasswordMgrWithDefaultRealm()
            manager.add_password(None, self.base, self.user, self.password)
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                       urllib.request.HTTPDigestAuthHandler(manager), urllib.request.HTTPBasicAuthHandler(manager))
            with opener.open(req, timeout=4) as response:
                root = ET.fromstring(response.read())
        except urllib.error.HTTPError as exc:
            raise RuntimeError(f"ONVIF retornou HTTP {exc.code}") from None
        except (OSError, ET.ParseError) as exc:
            raise RuntimeError("Sem resposta ONVIF válida") from None
        if any(e.tag.rsplit("}", 1)[-1] == "Fault" for e in root.iter()):
            raise RuntimeError(first_text(root, "Text") or "Comando recusado pela câmera")
        return root

    def move(self, x, y):
        # Pulso curto; o Stop explícito também é enviado pelo aplicativo.
        self.call("PTZ", PTZ, f'<m:ContinuousMove><m:ProfileToken>{escape(self.profile)}</m:ProfileToken>'
                  f'<m:Velocity><tt:PanTilt x="{x:.2f}" y="{y:.2f}"/></m:Velocity>'
                  '<m:Timeout>PT0.5S</m:Timeout></m:ContinuousMove>')

    def stop(self):
        self.call("PTZ", PTZ, f'<m:Stop><m:ProfileToken>{escape(self.profile)}</m:ProfileToken>'
                  '<m:PanTilt>true</m:PanTilt><m:Zoom>true</m:Zoom></m:Stop>')

    def night(self, mode):
        if mode not in ("AUTO", "ON", "OFF"):
            raise ValueError("Modo inválido")
        self.call("Imaging", IMAGING, f'<m:SetImagingSettings><m:VideoSourceToken>{escape(self.source)}</m:VideoSourceToken>'
                  f'<m:ImagingSettings><tt:IrCutFilter>{mode}</tt:IrCutFilter></m:ImagingSettings>'
                  '<m:ForcePersistence>false</m:ForcePersistence></m:SetImagingSettings>')
