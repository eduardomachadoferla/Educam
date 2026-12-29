import os, sys, time, queue, threading, shutil, subprocess, uuid
from pathlib import Path
from datetime import datetime, timedelta
import tkinter as tk
from tkinter import ttk, messagebox, filedialog, simpledialog
from PIL import Image, ImageTk
import cv2
import numpy as np
from core import DATA, DEFAULT_CAMERA, ensure_data, load_cameras, save_cameras, media_path, open_folder
from onvif import Onvif
from engine import Stream, redact, FFMPEG, CREATE
from services import History, discovery, notify, media_files, storage_used, clean_storage

BG="#111722"; DARK="#0b111b"; PANEL="#1b2533"; EDGE="#334155"; TEXT="#f2f6fc"; MUTED="#a2b1c4"; TEAL="#64e5c5"; RED="#ff8588"; GOLD="#f5c677"
FONT="Segoe UI"

def lab(parent,text="",size=10,fg=TEXT,bg=PANEL,bold=False,**opts):
    return tk.Label(parent,text=text,font=(FONT,size,"bold" if bold else "normal"),bg=bg,fg=fg,**opts)
def btn(parent,text,command,accent=False,**opts):
    return tk.Button(parent,text=text,command=command,bg=TEAL if accent else EDGE,fg=DARK if accent else TEXT,
        activebackground="#83eccc" if accent else "#41556e",activeforeground=DARK if accent else TEXT,
        relief="flat",bd=0,highlightthickness=0,font=(FONT,10,"bold"),cursor="hand2",padx=9,pady=5,**opts)
def panel(parent,**opts):return tk.Frame(parent,bg=PANEL,**opts)
def entry(parent,var,width=18,secret=False):
    return tk.Entry(parent,textvariable=var,width=width,bg=DARK,fg=TEXT,insertbackground=TEXT,relief="flat",font=(FONT,10),show="*" if secret else "")
def combo(parent,var,values,width=15):
    return ttk.Combobox(parent,textvariable=var,values=values,state="readonly",width=width)
def check(parent,text,var,cmd=None):
    return tk.Checkbutton(parent,text=text,variable=var,command=cmd,bg=PANEL,fg=TEXT,selectcolor=DARK,activebackground=PANEL,activeforeground=TEXT,highlightthickness=0,font=(FONT,10),anchor="w")
def render(widget,frame,w,h):
    if w<30 or h<30:return
    ih,iw=frame.shape[:2];r=min(w/iw,h/ih)
    img=cv2.resize(frame,(max(1,int(iw*r)),max(1,int(ih*r))),interpolation=cv2.INTER_AREA if r<1 else cv2.INTER_LINEAR)
    photo=ImageTk.PhotoImage(Image.fromarray(cv2.cvtColor(img,cv2.COLOR_BGR2RGB)))
    widget.configure(image=photo,text="");widget.image=photo

class CameraDialog(tk.Toplevel):
    def __init__(self,app,index=None,seed=None):
        super().__init__(app.root);self.app=app;self.index=index
        self.title("Configurar câmera");self.configure(bg=PANEL);self.transient(app.root);self.grab_set()
        c=app.cameras[index] if index is not None else {**DEFAULT_CAMERA,"name":"Nova câmera","host":"",**(seed or {})}
        self.fields={}
        frame=panel(self,padx=20,pady=16);frame.pack()
        lab(frame,"Configurar dispositivo",17,bold=True).grid(row=0,columnspan=2,sticky="w",pady=(0,10))
        for i,(key,name,default) in enumerate([("name","Nome",""),("host","IP / host",""),("port","Porta RTSP",554),
                 ("path","Stream principal","/0/av0"),("subpath","Stream econômico","/0/av1"),
                 ("user","Usuário","admin"),("password","Senha (sessão)",""),("onvif_port","Porta ONVIF",80),
                 ("profile","Perfil ONVIF","Profile_1")],1):
            var=tk.StringVar(value=str(c.get(key,default))); self.fields[key]=var
            lab(frame,name,10,MUTED).grid(row=i,column=0,sticky="w",pady=4,padx=(0,15))
            entry(frame,var,28,key=="password").grid(row=i,column=1,ipady=5,pady=4)
        lab(frame,"A senha não é gravada no computador.",9,MUTED).grid(row=10,columnspan=2,sticky="w",pady=8)
        btn(frame,"Salvar",self.save,True).grid(row=11,column=1,sticky="e")
        btn(frame,"Cancelar",self.destroy).grid(row=11,column=0,sticky="w")
    def save(self):
        c={k:v.get().strip() if k!="password" else v.get() for k,v in self.fields.items()}
        try:
            for k in ("port","onvif_port"):
                c[k]=int(c[k]);assert 1<=c[k]<=65535
            assert c["name"] and c["host"] and not any(x in c["host"] for x in "/@?# ")
            assert c["path"].startswith("/") and c["subpath"].startswith("/")
        except Exception:messagebox.showerror("Configuração","Confira nome, host, portas e caminhos.",parent=self);return
        if self.index is None:self.app.cameras.append(c);i=len(self.app.cameras)-1
        else:self.app.cameras[self.index]=c;i=self.index
        save_cameras(self.app.cameras);self.app.active=i;self.destroy();self.app.rebuild()

class Player(tk.Toplevel):
    def __init__(self,app,path):
        super().__init__(app.root);self.app=app;self.path=path;self.title(path.name);self.configure(bg=BG);self.geometry("920x600")
        self.protocol("WM_DELETE_WINDOW",self.close);self.playing=True;self.dead=False;self.temp=None
        self.cap=cv2.VideoCapture(str(path))
        if not self.cap.isOpened():
            # Relative ASCII file avoids OpenCV Windows Unicode path bug.
            self.cap.release();self.temp=Path("play_"+uuid.uuid4().hex+path.suffix)
            try:shutil.copyfile(path,self.temp);self.cap=cv2.VideoCapture(str(self.temp))
            except OSError:pass
        self.video=lab(self,"Abrindo vídeo...",13,MUTED,DARK);self.video.pack(fill="both",expand=True)
        self.fps=self.cap.get(cv2.CAP_PROP_FPS) or 15
        self.count=int(self.cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if not self.cap.isOpened():self.video.config(text="Não foi possível reproduzir este arquivo. Abra na pasta local.")
        bar=panel(self,padx=10,pady=8);bar.pack(fill="x")
        btn(bar,"Pausar / continuar",self.toggle).pack(side="left",padx=3)
        self.clock=lab(bar,"0:00",10,MUTED);self.clock.pack(side="left",padx=6)
        btn(bar,"Exportar trecho",lambda:self.app.export_segment(path,self)).pack(side="right",padx=3)
        self.position=tk.DoubleVar()
        self.timeline=ttk.Scale(bar,from_=0,to=max(1,self.count/self.fps),variable=self.position)
        self.timeline.pack(side="left",fill="x",expand=True,padx=10)
        self.timeline.bind("<ButtonRelease-1>",self.seek)
        self.after(30,self.tick)
    def toggle(self):self.playing=not self.playing
    def seek(self,e=None):
        self.cap.set(cv2.CAP_PROP_POS_MSEC,self.position.get()*1000)
        if not self.playing:
            ok,f=self.cap.read()
            if ok:render(self.video,f,self.video.winfo_width(),self.video.winfo_height())
    def tick(self):
        if self.dead:return
        if self.playing and self.cap.isOpened():
            ok,frame=self.cap.read()
            if ok:
                render(self.video,frame,self.video.winfo_width(),self.video.winfo_height())
                sec=self.cap.get(cv2.CAP_PROP_POS_FRAMES)/self.fps
                self.position.set(sec);self.clock.config(text=f"{int(sec)//60}:{int(sec)%60:02}")
            else:self.playing=False
        self.after(max(20,int(1000/self.fps)),self.tick)
    def close(self):
        self.dead=True;self.cap.release()
        if self.temp:
            try:self.temp.unlink()
            except OSError:pass
        self.destroy()

class App:
    def __init__(self,root,demo):
        ensure_data();self.root=root;self.demo=demo;self.events=queue.Queue();self.history=History(demo)
        self.cameras=load_cameras()
        if demo:self.cameras=[{**DEFAULT_CAMERA,"name":f"Simulação {i+1}"} for i in range(4)]
        self.active=0;self.streams={};self.retired=[];self.tiles={};self.last={};self.closed=False
        self.mode=tk.StringVar(value="Rápido");self.grid=tk.StringVar(value="1");self.theme=tk.StringVar(value="Escuro")
        self.motion=tk.BooleanVar(value=False);self.track=tk.BooleanVar(value=False);self.heat=tk.BooleanVar(value=False)
        self.privacy=tk.StringVar(value="Nenhuma");self.sensitivity=tk.IntVar(value=55)
        self.settings_by_camera={};self.busy=False;self.last_track=0;self.last_notify=0
        self.notify_enabled=tk.BooleanVar(value=False);self.notification={};self.purge=tk.BooleanVar(value=False)
        self.limit=tk.StringVar(value="10");self.last_cleanup=0;self.full=None;self.full_video=None
        self.record_states={};self.pending=set();self.media_paths=[];self.file_filter=tk.StringVar();self.date_filter=tk.StringVar()
        self.camera_filter=tk.StringVar();self.event_filter=tk.StringVar()
        root.title("EduCam 2.0 | Central local");root.geometry("1280x750");root.minsize(950,620);root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW",self.close)
        self.style=ttk.Style();self.style.theme_use("clam");self.apply_theme()
        self.build();self.rebuild();self.refresh_history();self.root.after(60,self.poll)
    def apply_theme(self):
        global BG,DARK,PANEL,EDGE,TEXT,MUTED,TEAL
        if self.theme.get()=="Claro":BG="#e5eaf1";DARK="#f4f7fc";PANEL="#ffffff";EDGE="#d4deea";TEXT="#1c2939";MUTED="#4d617b";TEAL="#39c9a8"
        else:BG="#111722";DARK="#0b111b";PANEL="#1b2533";EDGE="#334155";TEXT="#f2f6fc";MUTED="#a2b1c4";TEAL="#64e5c5"
        self.style.configure("TNotebook",background=BG,borderwidth=0)
        self.style.configure("TNotebook.Tab",font=(FONT,10,"bold"),padding=(16,8),background=EDGE,foreground=TEXT)
        self.style.map("TNotebook.Tab",background=[("selected",PANEL)],foreground=[("selected",TEXT)])
        self.style.configure("Treeview",font=(FONT,10),background=PANEL,fieldbackground=PANEL,foreground=TEXT,rowheight=26,borderwidth=0)
        self.style.configure("Treeview.Heading",font=(FONT,10,"bold"),background=EDGE,foreground=TEXT)
    def build(self):
        head=tk.Frame(self.root,bg=DARK,padx=18,pady=9);head.pack(fill="x")
        lab(head,"●",20,TEAL,DARK,True).pack(side="left",padx=(0,8))
        lab(head,"EduCam",23,TEXT,DARK,True).pack(side="left")
        lab(head,"2.0",11,MUTED,DARK).pack(side="left",padx=9)
        self.clock=lab(head,"",10,MUTED,DARK);self.clock.pack(side="right")
        self.overview=lab(head,"",10,TEAL,DARK,True);self.overview.pack(side="right",padx=20)
        btn(head,"Minimizar e manter ativo",self.root.iconify).pack(side="right",padx=8)
        self.nb=ttk.Notebook(self.root);self.nb.pack(fill="both",expand=True,padx=12,pady=(10,12))
        watch=panel(self.nb);self.nb.add(watch,text="Monitoramento")
        self.history_tab=panel(self.nb,padx=14,pady=14);self.nb.add(self.history_tab,text="Eventos e resumo")
        self.record_tab=panel(self.nb,padx=14,pady=14);self.nb.add(self.record_tab,text="Gravações")
        config=panel(self.nb,padx=18,pady=14);self.nb.add(config,text="Configurações")
        watch.grid_columnconfigure(1,weight=1);watch.grid_rowconfigure(0,weight=1)
        left=panel(watch,padx=10,pady=10);left.grid(row=0,column=0,sticky="nsew")
        lab(left,"Câmeras",16,bold=True).pack(anchor="w")
        self.camlist=tk.Listbox(left,width=21,height=6,font=(FONT,10),bg=DARK,fg=TEXT,selectbackground=EDGE,selectforeground=TEXT,bd=0,highlightthickness=0,exportselection=False)
        self.camlist.pack(fill="x",pady=8);self.camlist.bind("<<ListboxSelect>>",self.select_list)
        for name,cmd in [("Adicionar",lambda:CameraDialog(self)),("Editar",self.edit),("Descobrir ONVIF",self.discover),("Remover",self.remove)]:
            b=btn(left,name,cmd);b.pack(fill="x",pady=3)
            if self.demo:b.config(state="disabled")
        lab(left,"Grade",10,MUTED).pack(anchor="w",pady=(12,4))
        cb=combo(left,self.grid,["1","4","9","16"],14);cb.pack(fill="x");cb.bind("<<ComboboxSelected>>",lambda e:self.rebuild())
        lab(left,"Qualidade / latência",10,MUTED).pack(anchor="w",pady=(12,4))
        cb=combo(left,self.mode,["Rápido","Econômico","Compatível","UDP experimental"],17);cb.pack(fill="x");cb.bind("<<ComboboxSelected>>",lambda e:self.rebuild(force=True))
        btn(left,"Reconectar",lambda:self.rebuild(force=True),True).pack(fill="x",pady=10)
        center=panel(watch);center.grid(row=0,column=1,sticky="nsew",padx=(8,8))
        self.grid_area=tk.Frame(center,bg=DARK);self.grid_area.pack(fill="both",expand=True)
        bar=panel(center,padx=6,pady=7);bar.pack(fill="x")
        self.snap=btn(bar,"Capturar",self.snapshot);self.snap.pack(side="left",padx=2)
        self.rec=btn(bar,"● Gravar",self.record,True);self.rec.pack(side="left",padx=2)
        btn(bar,"Tela cheia",self.fullscreen).pack(side="right",padx=2)
        self.info=lab(center,"",9,MUTED,anchor="w");self.info.pack(fill="x",padx=8,pady=3)
        self.log_line=lab(center,"Pronto",9,MUTED,anchor="w");self.log_line.pack(fill="x",padx=8,pady=(0,6))
        right=panel(watch,padx=10,pady=10);right.grid(row=0,column=2,sticky="nsew")
        lab(right,"Controles",16,bold=True).pack(anchor="w")
        self.control_name=lab(right,"",10,MUTED,wraplength=190,anchor="w");self.control_name.pack(fill="x",pady=(4,7))
        arrows=panel(right);arrows.pack()
        for row,col,txt,x,y in [(0,1,"↑",0,1),(1,0,"←",-1,0),(1,2,"→",1,0),(2,1,"↓",0,-1)]:
            btn(arrows,txt,lambda x=x,y=y:self.move(x,y),width=3).grid(row=row,column=col,padx=3,pady=3)
        btn(arrows,"■",lambda:self.control(lambda c:c.stop(),"Parada"),width=3).grid(row=1,column=1,padx=3,pady=3)
        self.speed=tk.IntVar(value=35);lab(right,"Velocidade",9,MUTED).pack(anchor="w",pady=(4,0))
        ttk.Scale(right,from_=10,to=100,variable=self.speed).pack(fill="x",pady=3)
        night=panel(right);night.pack(fill="x",pady=5)
        for title,mode in [("Auto","AUTO"),("IR +","OFF"),("IR −","ON")]:btn(night,title,lambda m=mode:self.control(lambda c:c.night(m),"Visão noturna")).pack(side="left",padx=2,expand=True)
        lab(right,"Motion / privacidade",10,MUTED,bold=True).pack(anchor="w",pady=(9,3))
        check(right,"Detectar movimento",self.motion,self.sync_settings).pack(fill="x")
        check(right,"Seguir movimento",self.track,self.toggle_track).pack(fill="x")
        check(right,"Mapa de calor",self.heat).pack(fill="x")
        ttk.Scale(right,from_=0,to=100,variable=self.sensitivity,command=lambda v:self.sync_settings()).pack(fill="x",pady=3)
        lab(right,"Máscara de privacidade local",9,MUTED).pack(anchor="w",pady=(7,4))
        cb=combo(right,self.privacy,["Nenhuma","Esquerda","Direita","Completa"],17);cb.pack(fill="x");cb.bind("<<ComboboxSelected>>",lambda e:self.sync_settings())
        lab(right,"Não identifica pessoas ou animais.",9,MUTED,wraplength=190,justify="left").pack(anchor="w",pady=4)
        self.build_history();self.build_records();self.build_config(config)
        self.nb.bind("<<NotebookTabChanged>>",lambda e:(self.last.clear(),self.refresh_history()))
    def build_history(self):
        t=self.history_tab
        self.summary=lab(t,"",14,bold=True,anchor="w");self.summary.pack(fill="x",pady=(0,12))
        row=panel(t);row.pack(fill="x",pady=(0,8))
        for txt,var in [("Data AAAA-MM-DD",self.date_filter),("Câmera",self.camera_filter),("Evento",self.event_filter)]:
            lab(row,txt,10,MUTED).pack(side="left",padx=(4,4));entry(row,var,16).pack(side="left",ipady=5,padx=(0,8))
        btn(row,"Filtrar",self.refresh_history).pack(side="left")
        btn(row,"Resumo TXT",self.export_summary).pack(side="right")
        self.tree=ttk.Treeview(t,columns=("data","camera","kind","info"),show="headings")
        for col,title,w in [("data","Data e hora",165),("camera","Câmera",190),("kind","Evento",180),("info","Detalhes",420)]:
            self.tree.heading(col,text=title);self.tree.column(col,width=w)
        scroll=ttk.Scrollbar(t,command=self.tree.yview);self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y");self.tree.pack(fill="both",expand=True)
    def build_records(self):
        t=self.record_tab;lab(t,"Biblioteca de gravações",18,bold=True).pack(anchor="w")
        row=panel(t);row.pack(fill="x",pady=10)
        lab(row,"Buscar por data ou câmera",10,MUTED).pack(side="left");entry(row,self.file_filter,24).pack(side="left",ipady=5,padx=8)
        btn(row,"Buscar",self.refresh_records).pack(side="left");btn(row,"Abrir pasta",lambda:open_folder(DATA/"gravacoes")).pack(side="right")
        self.files=ttk.Treeview(t,columns=("name","size","time"),show="headings",selectmode="browse")
        for col,title,w in [("name","Arquivo",550),("size","Tamanho",100),("time","Data",190)]:
            self.files.heading(col,text=title);self.files.column(col,width=w)
        scroll=ttk.Scrollbar(t,command=self.files.yview);self.files.configure(yscrollcommand=scroll.set)
        self.files.pack(fill="both",expand=True,side="top");self.files.bind("<Double-1>",lambda e:self.play())
        row=panel(t);row.pack(fill="x",pady=8)
        btn(row,"Reproduzir",self.play,True).pack(side="left",padx=5)
        btn(row,"Exportar trecho",lambda:self.export_segment(self.selected_file())).pack(side="left",padx=5)
        self.storage_label=lab(row,"",10,MUTED);self.storage_label.pack(side="right")
    def build_config(self,t):
        lab(t,"Preferências",18,bold=True).pack(anchor="w")
        row=panel(t);row.pack(fill="x",pady=8)
        lab(row,"Tema",10,MUTED).pack(side="left",padx=(0,10));cb=combo(row,self.theme,["Escuro","Claro"]);cb.pack(side="left")
        cb.bind("<<ComboboxSelected>>",lambda e:self.switch_theme())
        lab(t,"Armazenamento",14,bold=True).pack(anchor="w",pady=(15,5))
        row=panel(t);row.pack(fill="x");check(row,"Excluir gravações mais antigas ao exceder o limite",self.purge,self.confirm_purge).pack(side="left")
        entry(row,self.limit,8).pack(side="left",ipady=5,padx=9);lab(row,"GB").pack(side="left")
        lab(t,"A limpeza é opcional e nunca inclui capturas. Arquivos em gravação são protegidos.",10,MUTED,wraplength=720,justify="left").pack(anchor="w",pady=6)
        lab(t,"Notificações por mensagem",14,bold=True).pack(anchor="w",pady=(14,5))
        check(t,"Enviar alertas de movimento (somente texto)",self.notify_enabled,self.notify_toggle).pack(anchor="w")
        self.provider=tk.StringVar(value="Telegram");self.token=tk.StringVar();self.target=tk.StringVar();self.phone_id=tk.StringVar();self.graph_version=tk.StringVar()
        form=panel(t);form.pack(anchor="w",pady=8)
        for i,(name,var) in enumerate([("Canal",self.provider),("Token da API",self.token),("Chat ID / telefone",self.target),("ID do telefone (WhatsApp)",self.phone_id),("Versão Graph (WhatsApp)",self.graph_version)]):
            lab(form,name,10,MUTED).grid(row=i,column=0,sticky="w",padx=(0,18),pady=4)
            widget=combo(form,var,["Telegram","WhatsApp"],30) if i==0 else entry(form,var,35,i==1)
            widget.grid(row=i,column=1,sticky="ew",ipady=3)
        btn(t,"Enviar mensagem de teste",self.test_notification).pack(anchor="w",pady=8)
        lab(t,"O envio depende de conta/API autorizada. Tokens permanecem apenas na memória. WhatsApp exige configuração Cloud API e janela de conversa permitida.",9,MUTED,wraplength=720,justify="left").pack(anchor="w")
    def switch_theme(self):
        # Recolor all panels without restarting streams or losing session tokens.
        before=(BG,DARK,PANEL,EDGE,TEXT,MUTED,TEAL);self.apply_theme();after=(BG,DARK,PANEL,EDGE,TEXT,MUTED,TEAL)
        palette=dict(zip(before,after))
        def walk(w):
            for key in ("background","foreground","activebackground","activeforeground","selectbackground","selectforeground","selectcolor","insertbackground","highlightbackground"):
                try:
                    old=w.cget(key)
                    if old in palette:w.configure(**{key:palette[old]})
                except tk.TclError:pass
            for child in w.winfo_children():walk(child)
        walk(self.root)
    def select_list(self,e=None):
        sel=self.camlist.curselection()
        if not sel:return
        i=sel[0]
        if i!=self.active:
            self.active=i
            if i not in self.tiles or self.grid.get()=="1":self.rebuild()
            else:self.select(i)
    def select(self,i):
        self.active=i
        if i<len(self.cameras):
            self.control_name.config(text=self.cameras[i]["name"])
        for idx,t in self.tiles.items():t[0].config(bg=TEAL if idx==i else EDGE)
        self.camlist.selection_clear(0,"end")
        if i<len(self.cameras):self.camlist.selection_set(i)
        saved=self.settings_by_camera.get(i,{})
        self.motion.set(saved.get("motion",False));self.track.set(False)
        self.privacy.set(saved.get("privacy","Nenhuma"));self.sensitivity.set(saved.get("sensitivity",55))
        self.sync_settings()
    def rebuild(self,force=False):
        if self.active>=len(self.cameras):self.active=max(0,len(self.cameras)-1)
        self.camlist.delete(0,"end")
        for c in self.cameras:self.camlist.insert("end",c["name"])
        n=int(self.grid.get()); start=(self.active//n)*n if n>1 else self.active
        ids=list(range(start,min(start+n,len(self.cameras))))
        for i,s in list(self.streams.items()):
            if i not in ids or force or s.camera!=self.cameras[i]:
                s.stop();self.retired.append(s);self.streams.pop(i);self.pending.discard(i);self.record_states.pop(i,None)
        for w in self.grid_area.winfo_children():w.destroy()
        self.tiles={};self.last={}
        dim=int(n**.5)
        for k in range(4):
            self.grid_area.grid_rowconfigure(k,weight=1 if k<dim else 0,uniform="r" if k<dim else "")
            self.grid_area.grid_columnconfigure(k,weight=1 if k<dim else 0,uniform="c" if k<dim else "")
        for k in range(n):
            i=start+k
            holder=tk.Frame(self.grid_area,bg=EDGE,padx=2,pady=2)
            holder.grid(row=k//dim,column=k%dim,sticky="nsew",padx=2,pady=2)
            holder.grid_rowconfigure(1,weight=1);holder.grid_columnconfigure(0,weight=1)
            name=self.cameras[i]["name"] if i<len(self.cameras) else "Sem câmera"
            title=lab(holder,name,10,TEXT,PANEL,True,anchor="w",padx=5);title.grid(row=0,column=0,sticky="ew")
            canvas=lab(holder,"Conectando..." if i in ids else "Vazio",10,MUTED,DARK)
            canvas.grid(row=1,column=0,sticky="nsew")
            if i not in ids:continue
            self.tiles[i]=(holder,canvas,title)
            for widget in (holder,title,canvas):widget.bind("<Button-1>",lambda e,i=i:self.select(i))
            if i not in self.streams:
                mode=self.mode.get()
                if n>=4 and mode=="Rápido":mode="Econômico"
                s=Stream(self.cameras[i],i,self.events,mode,self.demo)
                self.streams[i]=s;conf=self.settings_by_camera.get(i,{})
                s.motion=conf.get("motion",False);s.privacy=conf.get("privacy","Nenhuma");s.sensitivity=conf.get("sensitivity",55);s.start()
        self.retired=[s for s in self.retired if s.thread.is_alive() or (s.recorder and s.recorder.thread.is_alive())]
        self.select(self.active)
    def edit(self):
        if self.cameras:CameraDialog(self,self.active)
    def remove(self):
        if not self.cameras:return
        if not messagebox.askyesno("Remover","Remover da lista, sem alterar a câmera?",parent=self.root):return
        for s in self.streams.values():s.stop();self.retired.append(s)
        self.streams.clear();self.record_states.clear();self.pending.clear();self.settings_by_camera.clear()
        self.cameras.pop(self.active);save_cameras(self.cameras);self.rebuild()
    def discover(self):
        self.log("Buscando dispositivos ONVIF na rede local…")
        def work():
            try:self.events.put((None,"discovery",discovery()))
            except Exception:self.events.put((None,"discovery",[]))
        threading.Thread(target=work,daemon=True).start()
    def discovery_result(self,rows):
        win=tk.Toplevel(self.root);win.title("Dispositivos descobertos");win.configure(bg=PANEL);win.transient(self.root)
        lab(win,"Selecione um dispositivo",15,bold=True).pack(anchor="w",padx=15,pady=10)
        listing=tk.Listbox(win,width=65,height=6,font=(FONT,10));listing.pack(padx=15)
        for host,port,url in rows:listing.insert("end",f"{host}:{port}   •   {url}")
        if not rows:lab(win,"Nenhuma resposta WS-Discovery; adicione o IP manualmente.",10,MUTED).pack(padx=15,pady=10)
        def add():
            s=listing.curselection()
            if s:
                host,port,_=rows[s[0]];win.destroy();CameraDialog(self,seed={"name":"ONVIF "+host,"host":host,"onvif_port":port})
        btn(win,"Configurar selecionada",add,True).pack(pady=10)
    def sync_settings(self):
        i=self.active
        conf={"motion":self.motion.get(),"privacy":self.privacy.get(),"sensitivity":self.sensitivity.get()}
        self.settings_by_camera[i]=conf
        s=self.streams.get(i)
        if s:
            if s.privacy!=conf["privacy"]:s.background_reset=True
            s.motion=conf["motion"];s.privacy=conf["privacy"];s.sensitivity=conf["sensitivity"]
        if not self.motion.get():self.track.set(False)
    def toggle_track(self):
        if self.track.get():
            if not messagebox.askyesno("Rastreamento experimental","A câmera pode girar fisicamente para seguir movimento genérico. Não identifica pessoas. Ativar?",parent=self.root):
                self.track.set(False);return
            self.motion.set(True);self.sync_settings()
    def control(self,fn,title,auto=False):
        if self.demo or self.active not in self.streams or self.busy:return
        s=self.streams[self.active];self.busy=True;s.background_reset=True
        def work():
            try:
                fn(Onvif(s.camera));self.events.put((s,"control",title+" — comando enviado."))
            except Exception as e:self.events.put((s,"control",title+" — "+str(e)[:120]))
        threading.Thread(target=work,daemon=True).start()
    def move(self,x,y,auto=False):
        speed=(.22 if auto else self.speed.get()/100)
        def action(c):
            try:c.move(x*speed,y*speed);time.sleep(.25)
            finally:
                try:c.stop()
                except Exception:pass
        self.control(action,"Rastreamento" if auto else "Movimentação",auto)
    def snapshot(self):
        s=self.streams.get(self.active)
        if not s:return
        _,frame,_=s.latest()
        if frame is None:return
        path=media_path("capturas",s.camera["name"],"jpg")
        try:Image.fromarray(cv2.cvtColor(redact(frame,s.privacy),cv2.COLOR_BGR2RGB)).save(path,quality=95);self.event(s,"Captura",path.name)
        except OSError:self.log("Falha ao salvar a foto.")
    def record(self):
        s=self.streams.get(self.active)
        if not s or self.active in self.pending:return
        if self.record_states.get(self.active,False):
            s.stop_record();self.pending.add(self.active)
        else:
            s.start_record();self.pending.add(self.active)
    def log(self,text):
        self.log_line.config(text=text)
    def event(self,s,kind,info=""):
        name=s.camera["name"] if s else "Sistema"
        self.history.add(name,kind,info);self.log(f"{name} • {kind} {info}")
    def refresh_history(self):
        if not hasattr(self,"tree"):return
        self.tree.delete(*self.tree.get_children())
        for ts,c,k,info in self.history.query(self.date_filter.get(),self.camera_filter.get(),self.event_filter.get()):
            self.tree.insert("","end",values=(ts.replace("T"," "),c,k,info))
        stats="  |  ".join(f"{k}: {n}" for k,n in self.history.summary()) or "Nenhum evento hoje"
        self.summary.config(text="Hoje • "+stats)
        self.refresh_records()
    def export_summary(self):
        path=filedialog.asksaveasfilename(parent=self.root,defaultextension=".txt",initialfile="resumo-"+datetime.now().strftime("%Y-%m-%d")+".txt")
        if path:
            rows=self.history.query(datetime.now().strftime("%Y-%m-%d"))
            Path(path).write_text("EduCam — resumo diário\n"+"\n".join(" | ".join(row) for row in rows),encoding="utf-8")
    def refresh_records(self):
        if not hasattr(self,"files"):return
        self.files.delete(*self.files.get_children());self.media_paths=[]
        query=self.file_filter.get().lower().replace("-","")
        active={str(s.recorder.target) for s in list(self.streams.values())+self.retired if s.recorder and s.recorder.thread.is_alive()}
        for p in media_files():
            if str(p) in active or query not in p.name.lower().replace("-",""):continue
            self.files.insert("","end",iid=str(len(self.media_paths)),values=(p.name,f"{p.stat().st_size/(1024**2):.1f} MB",datetime.fromtimestamp(p.stat().st_mtime).strftime("%d/%m/%Y %H:%M")))
            self.media_paths.append(p)
        self.storage_label.config(text=f"Total local: {storage_used()/1024**3:.2f} GB")
    def selected_file(self):
        sel=self.files.selection()
        return self.media_paths[int(sel[0])] if sel else None
    def play(self):
        p=self.selected_file()
        if p:Player(self,p)
    def export_segment(self,path,parent=None):
        if not path or not FFMPEG:return
        parent=parent or self.root
        start=simpledialog.askfloat("Exportar trecho","Início em segundos:",minvalue=0,parent=parent)
        if start is None:return
        end=simpledialog.askfloat("Exportar trecho","Fim em segundos:",minvalue=start+.1,parent=parent)
        if end is None:return
        dest=filedialog.asksaveasfilename(parent=parent,defaultextension=".mp4",filetypes=[("MP4","*.mp4")])
        if not dest or Path(dest).resolve()==path.resolve():return
        def work():
            try:
                # file handles provide Windows Unicode support for input and destination
                with path.open("rb") as source,open(dest,"wb") as output:
                    p=subprocess.run([FFMPEG,"-hide_banner","-loglevel","error","-i","pipe:0","-ss",str(start),"-t",str(end-start),
                    "-an","-c:v","mpeg4","-movflags","frag_keyframe+empty_moov","-f","mp4","pipe:1"],stdin=source,stdout=output,stderr=subprocess.DEVNULL,creationflags=CREATE)
                if p.returncode or Path(dest).stat().st_size<1024:raise RuntimeError()
                self.events.put((None,"message","Trecho exportado."))
            except Exception:self.events.put((None,"message","Não foi possível exportar o trecho."))
        threading.Thread(target=work,daemon=True).start()
    def confirm_purge(self):
        if self.demo:
            self.purge.set(False);return
        if self.purge.get() and not messagebox.askyesno("Limite","Permitir exclusão definitiva dos vídeos mais antigos para liberar espaço?",parent=self.root):self.purge.set(False)
    def notify_toggle(self):
        if self.notify_enabled.get():
            if self.demo or not self.token.get() or not self.target.get():
                self.notify_enabled.set(False);messagebox.showinfo("Notificações","Preencha as credenciais e use uma câmera real.");return
            self.notification=self.notification_config()
    def notification_config(self):
        return {"provider":self.provider.get(),"token":self.token.get(),"target":self.target.get(),"phone_id":self.phone_id.get(),"version":self.graph_version.get()}
    def test_notification(self):
        if self.demo:return
        self.send_notification("EduCam: mensagem de teste.",self.notification_config())
    def send_notification(self,text,config=None):
        conf=config or self.notification.copy()
        def work():
            try:notify(conf,text);self.events.put((None,"notification","Notificação enviada."))
            except Exception as e:self.events.put((None,"notification",str(e)))
        threading.Thread(target=work,daemon=True).start()
    def fullscreen(self):
        if self.full:return
        self.full=tk.Toplevel(self.root);self.full.attributes("-fullscreen",True);self.full.configure(bg=DARK)
        def close(e=None):self.full.destroy();self.full=None;self.full_video=None
        self.full.bind("<Escape>",close);self.full.protocol("WM_DELETE_WINDOW",close)
        btn(self.full,"Sair da tela cheia (Esc)",close).pack(anchor="e",padx=10,pady=6)
        self.full_video=lab(self.full,"Sem transmissão",14,MUTED,DARK);self.full_video.pack(fill="both",expand=True)
    def display(self,s,frame):
        frame=redact(frame,s.privacy)
        if s.index==self.active and self.heat.get():
            with s.lock:heat=s.heat.copy()
            if heat.max()>0:
                heat=cv2.resize(np.uint8(np.clip(heat/max(.1,heat.max())*255,0,255)),(frame.shape[1],frame.shape[0]))
                color=cv2.applyColorMap(heat,cv2.COLORMAP_JET)
                frame=np.where((heat>12)[:,:,None],(frame*.65+color*.35).astype(np.uint8),frame)
        return redact(frame,s.privacy)
    def poll(self):
        if self.closed:return
        now=time.monotonic()
        self.clock.config(text=datetime.now().strftime("%d/%m/%Y  %H:%M:%S"))
        while True:
            try:s,kind,*a=self.events.get_nowait()
            except queue.Empty:break
            if kind=="control":
                self.busy=False;self.log(a[0])
                if "—" in a[0] and "comando enviado" not in a[0] and self.track.get():self.track.set(False)
                continue
            if kind=="discovery":self.discovery_result(a[0]);continue
            if kind=="notification":self.log(a[0]);continue
            if kind=="message":self.log(a[0]);messagebox.showinfo("EduCam",a[0],parent=self.root);continue
            if kind=="saved":
                self.event(s,"Gravação",Path(a[0]).name);self.refresh_records();continue
            if s is None or self.streams.get(s.index)!=s:continue
            if kind=="status":
                self.event(s,"Estado",a[0])
                if a[0] not in ("Ao vivo","Demonstração") and s.index in self.tiles:
                    canvas=self.tiles[s.index][1];canvas.config(image="",text=a[0]);canvas.image=None;self.last.pop(s.index,None)
            elif kind=="record":self.record_states[s.index]=a[0];self.pending.discard(s.index)
            elif kind=="log":self.log(a[0])
            elif kind in ("motion","sustained","persistent"):
                name={"motion":"Movimento","sustained":"Movimento contínuo","persistent":"Mudança persistente"}[kind]
                self.event(s,name)
                if self.notify_enabled.get() and not self.demo and now-self.last_notify>60:
                    self.last_notify=now;self.send_notification(f"EduCam: {name} em {s.camera['name']} às {datetime.now():%H:%M}.")
        online=0
        for i,s in self.streams.items():
            tile=self.tiles.get(i)
            if not tile:continue
            _,canvas,title=tile;seq,frame,ts=s.latest()
            title.config(text=s.camera["name"]+"  •  "+("REC" if self.record_states.get(i) else s.state))
            if s.state in ("Ao vivo","Demonstração") and frame is not None:
                online+=1;w,h=canvas.winfo_width(),canvas.winfo_height()
                key=(seq,w,h,s.privacy,self.heat.get() and i==self.active)
                if self.nb.index(self.nb.select())==0 and key!=self.last.get(i):
                    render(canvas,self.display(s,frame),w,h);self.last[i]=key
                if self.full_video and i==self.active:render(self.full_video,self.display(s,frame),self.full_video.winfo_width(),self.full_video.winfo_height())
        self.overview.config(text=f"●  {online} online / {len(self.streams)} em exibição")
        s=self.streams.get(self.active)
        live=s and s.state in ("Ao vivo","Demonstração") and s.latest()[1] is not None
        self.snap.config(state="normal" if live else "disabled")
        rec=self.record_states.get(self.active,False)
        self.rec.config(text="■ Parar" if rec else "● Gravar",state="normal" if live and self.active not in self.pending else "disabled",bg=RED if rec else TEAL)
        if live:
            _,f,ts=s.latest();h,w=f.shape[:2]
            self.info.config(text=f"{w}×{h} • {s.fps:.1f} FPS recebidos • quadro local: {max(0,now-ts)*1000:.0f} ms • {s.mode} (não mede atraso da câmera)")
        else:self.info.config(text="Sem imagem ativa")
        if self.track.get() and live and not self.demo and not self.busy and now-self.last_track>3 and s.centroid:
            x,y,ts=s.centroid
            if now-ts<.5 and (abs(x-.5)>.23 or abs(y-.5)>.23):
                self.last_track=now;self.move(int(x>.73)-int(x<.27),int(y<.27)-int(y>.73),True)
        if self.purge.get() and now-self.last_cleanup>60:
            self.last_cleanup=now
            try:
                limit=int(float(self.limit.get())*1024**3);assert limit>0
                excluded=[x.recorder.target for x in list(self.streams.values())+self.retired if x.recorder and x.recorder.thread.is_alive()]
                n=clean_storage(limit,excluded)
                if n:self.event(None,"Limpeza",f"{n} gravação(ões) antiga(s)");self.refresh_records()
            except (ValueError,AssertionError,OSError):self.purge.set(False)
        self.root.after(80,self.poll)
    def close(self):
        self.closed=True
        workers=list(self.streams.values())+self.retired
        for s in workers:s.stop()
        for s in workers:s.join(5)
        self.root.destroy()

if __name__=="__main__":
    root=tk.Tk(); App(root,"--demo" in sys.argv);root.mainloop()
