"""Motor V10: DSP multirrasgo, seguimiento de pulso variable y caché segura.
No necesita modelos descargados ni conexión. Los resultados son estimaciones.
"""
import hashlib, json, os, tempfile, threading
from pathlib import Path
import numpy as np
from scipy import signal, ndimage, fft
import soundfile as sf

VERSION = '10.2'
ROOT = Path(__file__).resolve().parent / 'analisis_musical'
LOCK = threading.RLock()
SR, HOP, NFFT = 22050, 512, 2048
FR = SR / HOP


def scale(x, q=95):
    x=np.maximum(np.asarray(x,dtype=np.float32),0)
    return np.clip(x/(np.percentile(x,q)+1e-8),0,1)


def smooth(x, seconds):
    return ndimage.gaussian_filter1d(np.asarray(x,dtype=np.float32),max(.5, seconds*FR/3),mode='nearest',axis=0)


def decode(path, fallback=None, max_seconds=None):
    try:
        with sf.SoundFile(path) as f:
            sr=f.samplerate; n=-1 if max_seconds is None else int(max_seconds*sr)
            x=f.read(n,dtype='float32',always_2d=True).mean(axis=1)
    except (RuntimeError,OSError):
        if fallback is None: raise
        x,sr=fallback(path,max_seconds)
    if sr!=SR:
        from math import gcd
        g=gcd(sr,SR); x=signal.resample_poly(x,SR//g,sr//g)
    return np.nan_to_num(x).astype(np.float32,copy=False)


def fingerprint(path):
    h=hashlib.sha256(); h.update(VERSION.encode())
    with open(path,'rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()


def cache_load(key):
    try:
        with np.load(ROOT/(key+'.npz'),allow_pickle=False) as z:
            info=json.loads(str(z['meta'].item()))
            if info['analysis_version']!=VERSION: return None
            info.update({k:z[k] for k in z.files if k!='meta'})
            return info
    except (OSError,ValueError,KeyError,TypeError): return None


def cache_save(key,data):
    tmp=None
    try:
        ROOT.mkdir(exist_ok=True)
        arrays={k:v for k,v in data.items() if isinstance(v,np.ndarray)}
        meta={k:v for k,v in data.items() if k not in arrays}
        with tempfile.NamedTemporaryFile(dir=ROOT,suffix='.npz',delete=False) as f:
            tmp=f.name; np.savez_compressed(f,meta=np.array(json.dumps(meta,allow_nan=False)),**arrays)
        os.replace(tmp,ROOT/(key+'.npz'))
    except (OSError, ValueError, TypeError) as e:
        print(f"[PAC-RITMO] No se pudo guardar la caché: {e}", flush=True)
        # directorio de solo lectura: se puede jugar sin caché
    finally:
        if tmp and os.path.exists(tmp): os.unlink(tmp)


def tempo_track(env, duration):
    """Autocorrelación local + continuidad de tempo + programación dinámica de pulsos."""
    n=len(env); times=np.arange(n)/FR
    lo,hi=round(FR*60/205),round(FR*60/55)
    lags=np.arange(lo,hi+1); bp=60*FR/lags
    centers=np.arange(0,n,max(1,round(FR*2)))
    scores=[]; confidence=[]
    for c in centers:
        w=env[max(0,c-round(FR*6)):min(n,c+round(FR*6))].astype(float)
        w-=w.mean(); ac=signal.correlate(w,w,mode='full',method='fft')[len(w)-1:]
        ac=np.pad(ac,(0,max(0,2*hi+1-len(ac))))
        ac/=max(1e-8,ac[0]); sc=np.maximum(0,ac[lags])+.28*np.maximum(0,ac[2*lags]); sc*=np.exp(-.5*(np.log2(bp/120)/.9)**2)
        scores.append(sc); confidence.append(float(np.max(np.maximum(0,ac[lags]))))
    scores=np.asarray(scores); transition=2.0*np.abs(np.log2(bp[:,None]/bp[None,:])); prev=scores[0]; back=[]
    for sc in scores[1:]:
        cost=prev[:,None]-transition; idx=cost.argmax(axis=0); back.append(idx); prev=sc+cost[idx,np.arange(len(bp))]
    k=int(prev.argmax()); track=[k]
    for row in reversed(back): k=int(row[k]); track.append(k)
    lag=np.interp(np.arange(n),centers,lags[track[::-1]])
    local=60*FR/lag; bpm=float(np.median(local)); conf=float(np.clip(np.median(confidence),0,1))
    # Seguimiento de eventos reales, penaliza intervalos que no coinciden con el tempo local.
    dp=np.zeros(n); parent=np.full(n,-1,dtype=int); reward=scale(env,98)
    for i in range(n):
        a=max(0,i-int(lag[i]*1.55)); b=max(0,i-max(1,int(lag[i]*.65))+1)
        if b>a:
            js=np.arange(a,b); candidates=dp[js]-3.0*np.log((i-js)/lag[i])**2
            j=int(np.argmax(candidates)); best=candidates[j]
            if best>0: dp[i]=best; parent[i]=js[j]
        dp[i]+=.12+float(reward[i])
    last=max(0,n-int(2*lag[-1])); i=last+int(np.argmax(dp[last:])); beats=[]
    while i>=0:
        beats.append(i/FR); i=parent[i]
    beats=np.array(beats[::-1]);
    if conf<.06 or len(beats)<3 or np.max(env)<1e-7:
        bpm=120.; local[:]=120.; beats=np.arange(0,duration+.5,.5); conf=0.
    else:
        # Extender al inicio/final sin saltos de fase durante intros y silencios.
        while beats[0]>60/local[0]: beats=np.r_[beats[0]-60/local[0],beats]
        while beats[-1]<duration: beats=np.r_[beats,beats[-1]+60/local[-1]]
        bpm=float(60/np.median(np.diff(beats)))
    return beats.astype(np.float64), local.astype(np.float32), bpm, conf


def peaks(env, min_dist=.075):
    e=scale(env,98); baseline=ndimage.median_filter(e,size=max(3,int(FR*.6)//2*2+1),mode='nearest')
    idx,_=signal.find_peaks(e,height=np.maximum(.09,baseline+.055),prominence=.055,distance=max(1,int(FR*min_dist)))
    return [[float(i/FR),float(e[i])] for i in idx]


def musical_filters(freqs):
    """128 filtros Mel triangulares Slaney y 12 filtros cromáticos suaves.
    Implementación NumPy: no necesita importar Librosa/Numba para analizar.
    """
    def hzmel(h):
        h=np.asarray(h,dtype=float)
        return np.where(h<1000,h/(200/3),15+np.log(np.maximum(h,1e-9)/1000)/(np.log(6.4)/27))
    def melhz(m):
        return np.where(m<15,m*(200/3),1000*np.exp((m-15)*np.log(6.4)/27))
    edges=melhz(np.linspace(hzmel(25),hzmel(10000),130))
    lower=(freqs[None,:]-edges[:-2,None])/(edges[1:-1]-edges[:-2])[:,None]
    upper=(edges[2:,None]-freqs[None,:])/(edges[2:]-edges[1:-1])[:,None]
    mel=(np.maximum(0,np.minimum(lower,upper))* (2/(edges[2:]-edges[:-2]))[:,None]).astype(np.float32)
    midi=69+12*np.log2(np.maximum(freqs,1e-9)/440)
    dist=(midi[None,:]-np.arange(12)[:,None]+6)%12-6
    chroma=np.exp(-.5*(dist/.48)**2)*np.exp(-.5*((midi[None,:]-69)/24)**2)
    chroma/=np.maximum(chroma.sum(axis=0,keepdims=True),1e-12)
    chroma[:,freqs<120]=0
    return mel,chroma.astype(np.float32),edges[1:-1]


def analyze_pcm(x, progress=lambda p:None):
    x=np.asarray(x,dtype=np.float32); dur=len(x)/SR
    if dur<8: raise ValueError('La canción es muy corta (mínimo 8 s)')
    pad=np.pad(x,(NFFT//2,NFFT//2)); frames=np.lib.stride_tricks.sliding_window_view(pad,NFFT)[::HOP]; n=len(frames)
    mag=np.empty((n,NFFT//2+1),np.float32); rms=np.empty(n,np.float32); win=signal.windows.hann(NFFT,sym=False).astype(np.float32)
    for i in range(0,n,768):
        f=frames[i:i+768]; rms[i:i+len(f)]=np.sqrt(np.mean(f*f,axis=1)); mag[i:i+len(f)]=np.abs(fft.rfft(f*win,axis=1)); progress(.06+.20*min(n,i+768)/n)
    freqs=fft.rfftfreq(NFFT,1/SR); power=mag**2
    melbank,cbank,mf=musical_filters(freqs)
    mel=power@melbank.T; logmel=np.log1p(mel*10); flux=np.maximum(np.diff(logmel,axis=0,prepend=logmel[:1]),0)
    # HPSS con medianas en tiempo/frecuencia y máscaras suaves de Wiener.
    harmonic=ndimage.median_filter(mag,size=(17,1),mode='nearest'); percussive=ndimage.median_filter(mag,size=(1,17),mode='nearest')
    hmask=harmonic**2/(harmonic**2+percussive**2+1e-10); hp=power*hmask; pp=power*(1-hmask); del harmonic,percussive,hmask
    chroma=(hp@cbank.T).astype(np.float32)
    chroma/=np.maximum(chroma.sum(axis=1,keepdims=True),1e-9)
    per=pp.sum(axis=1)/(power.sum(axis=1)+1e-9); del hp,pp
    def band(a,b): return np.sqrt(power[:,(freqs>=a)&(freqs<b)].sum(axis=1))
    br,mi,hi=band(25,180),band(180,2200),band(2200,10000)
    centroid=(mag@freqs)/(mag.sum(axis=1)+1e-9); total=br+mi+hi+1e-9
    # bandas Mel de ataque, no etiquetas de instrumentos aislados
    eall=flux.mean(axis=1); eb=flux[:,mf<180].mean(axis=1); em=flux[:,(mf>=180)&(mf<2200)].mean(axis=1); eh=flux[:,mf>=2200].mean(axis=1)
    env=.5*scale(eall,98)+.35*scale(eb,98)+.15*scale(em,98)
    progress(.55); beats,local,bpm,conf=tempo_track(env,dur)
    onset=peaks(eall); kicks=peaks(eb); snares=peaks(em); hats=peaks(eh,.055)
    # Energía relativa y umbral absoluto: un silencio nunca se vuelve zona roja.
    rmsdb=20*np.log10(np.maximum(rms,1e-8)); gate=np.clip((rmsdb+60)/30,0,1)
    loud=np.clip((rmsdb-max(-65,float(np.percentile(rmsdb,10))-3))/(max(8,float(np.percentile(rmsdb,95)-np.percentile(rmsdb,10)))+3),0,1)
    density=smooth(np.isin(np.arange(n),[round(t*FR) for t,_ in onset]).astype(np.float32),1.4)*FR
    harmonic_change=scale(smooth(np.abs(np.diff(chroma,axis=0,prepend=chroma[:1])).sum(axis=1),.8))
    busy=np.clip((.34*smooth(loud,.7)+.26*scale(density)+.24*scale(smooth(env,.65))+.16*smooth(per,.65))*smooth(gate,.3),0,1)
    # Novedad de timbre, armonía, dinámica y densidad entre ventanas adyacentes.
    feat=np.c_[smooth(logmel[:,::4],.6),smooth(chroma,.6)*3,smooth(loud,.6)*3,scale(density)*2,smooth(per,.6)]
    feat=(feat-feat.mean(axis=0))/(feat.std(axis=0)+.15)
    k=max(2,round(FR*2)); avg=ndimage.uniform_filter1d(feat,size=k,axis=0,mode='nearest'); nov=np.zeros(n,np.float32)
    nov[k:-k]=np.sqrt(np.mean((avg[2*k:]-avg[:-2*k])**2,axis=1))
    novidx,_=signal.find_peaks(nov,height=max(.2,float(np.percentile(nov,82))),prominence=.12,distance=int(FR*5))
    bounds=[0]+[int(i) for i in novidx if i>FR*3 and i<n-FR*3]+[n]
    # Detectar clímax sostenidos y saltos de energía, no imponer cuota de zonas rojas.
    climax=smooth(busy,1.1)
    threshold=max(.46,.84*float(np.percentile(climax,95)),float(np.percentile(climax,60)))
    mask=(climax>=threshold)&(smooth(gate,.4)>.60)&(smooth(loud,.6)>.18)
    mask=ndimage.binary_closing(mask,structure=np.ones(max(1,round(FR*.45))))
    changes=np.flatnonzero(np.diff(np.r_[False,mask,False]))
    surges=[[float(a/FR),min(dur,float(b/FR))] for a,b in zip(changes[::2],changes[1::2]) if b-a>=FR*1.25]
    before=ndimage.uniform_filter1d(busy,size=max(3,round(FR)),mode='nearest'); q=max(1,round(FR*.65)); jump=np.zeros(n); jump[q:-q]=before[2*q:]-before[:-2*q]
    di,_=signal.find_peaks(jump,height=.17,prominence=.08,distance=round(FR*3)); drops=[float(i/FR) for i in di if busy[min(n-1,i+q)]>.53 and gate[i]>.4]
    # Etiquetas estructurales estimadas; repeticiones por distancia de perfil medio.
    segments=[]; profiles=[]
    for a,b in zip(bounds,bounds[1:]):
        sl=slice(a,b); v=float(busy[sl].mean()); profile=feat[sl].mean(axis=0); group=next((i for i,p in enumerate(profiles) if np.linalg.norm(p-profile)/np.sqrt(len(p))<.65),None)
        if group is None: group=len(profiles); profiles.append(profile)
        segments.append(dict(t0=float(a/FR),t1=min(dur,float(b/FR)),level=int(np.digitize(v,[.24,.43,.64])),busy=v,bright=float((hi/total)[sl].mean()),bassr=float((br/total)[sl].mean()),energy=float(loud[sl].mean()),pattern=group+1,percussion=float(per[sl].mean())))
    progress(.84)
    # Intervalos de silencio/actividad muy baja, sin confundirlos con clímax.
    quiet=ndimage.binary_closing(rmsdb<-55,structure=np.ones(max(1,round(FR*.15))))
    edges=np.flatnonzero(np.diff(np.r_[False,quiet,False]))
    silences=[[float(a/FR),min(dur,float(b/FR))] for a,b in zip(edges[::2],edges[1::2]) if b-a>=FR*.5]
    # Tonalidad estimada por correlación de perfiles Krumhansl-Schmuckler.
    keys=['Do','Do#','Re','Re#','Mi','Fa','Fa#','Sol','Sol#','La','La#','Si']; major=np.array([6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88]); minor=np.array([6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17]); c=(chroma*(gate*(1-per)*np.sqrt(np.maximum(rms,0)))[:,None]).mean(axis=0); cs=[]
    for template in (major,minor):
        for k in range(12):
            p=np.roll(template,k); cs.append(float(np.dot(c-c.mean(),p-p.mean())/(np.linalg.norm(c-c.mean())*np.linalg.norm(p-p.mean())+1e-9)))
    ix=int(np.argmax(cs)); key_conf=float(max(0,max(cs)-sorted(cs)[-2])); key=keys[ix%12]+(' mayor' if ix<12 else ' menor') if max(cs)>.30 and key_conf>.025 and float(np.mean(gate))>.08 and float(np.average(per,weights=gate+1e-8))<.8 else 'Indeterminada'
    variability=float(np.percentile(local,90)-np.percentile(local,10)); rate=len(onset)/dur
    rhythm=float(np.clip(.55*min(1,rate/7)+.25*min(1,variability/45)+.2*min(1,float(np.std(density))/3),0,1))
    difficulty=float(10*np.clip(.28*rhythm+.24*busy.mean()+.17*min(1,bpm/190)+.13*min(1,len(drops)*30/dur)+.10*min(1,float(np.std(busy))*3)+.08*harmonic_change.mean(),0,1))
    if np.max(rms)<1e-5: difficulty=0.; rhythm=0.
    def bandpairs(items): return [r[0] for r in items],[r[1] for r in items]
    ot,os_=bandpairs(onset); kt,ks=bandpairs(kicks); st,ss=bandpairs(snares); ht,hs=bandpairs(hats)
    data=dict(analysis_version=VERSION,duration=dur,bpm=bpm,spb=60/bpm,offset=float(beats[0]),frr=FR,beats=beats,tempo=local,beat_confidence=conf,key=key,key_confidence=key_conf,tempo_range=[float(np.percentile(local,10)),float(np.percentile(local,90))],complexity=10*rhythm,difficulty=difficulty,intensity=10*float(busy.mean()),percussion_ratio=float(np.average(per,weights=gate+1e-8)),silences=silences,segments=segments,sections=[[s['t0'],s['level']] for s in segments],surges=surges,drops=drops,onsets=onset,onset_t=ot,onset_s=os_,kick_t=kt,kick_s=ks,snare_t=st,snare_s=ss,hat_t=ht,hat_s=hs,bass=scale(smooth(br,.08)),mid=scale(smooth(mi,.08)),high=scale(smooth(hi,.08)),rms=(loud*gate).astype(np.float32),busy_curve=busy,spec=scale(logmel.reshape(n,32,4).mean(axis=2)),mel=np.asarray(np.clip(logmel/(np.percentile(logmel,98,axis=0)+1e-8),0,1)*255,dtype=np.uint8),chroma=np.asarray(chroma*255,dtype=np.uint8),percussive=smooth(per,.18),harmonic_change=harmonic_change,curve=np.interp(np.linspace(0,n-1,240),np.arange(n),busy).tolist(),feats=dict(bass=float(min(1,2*(br/total).mean())),high=float(min(1,2*(hi/total).mean())),rate=float(min(1,rate/7))))
    progress(.96); return data


def analyze(path,progress=None,fallback=None,max_seconds=None):
    pr=progress or (lambda p:None); pr(.01)
    with LOCK:  # limita memoria: vista previa y playlist no analizan en paralelo
        key=fingerprint(path) if max_seconds is None else None
        if key:
            d=cache_load(key)
            if d is not None: pr(1); return d
        x=decode(path,fallback,max_seconds); pr(.05); d=analyze_pcm(x,pr)
        if key: cache_save(key,d)
        pr(1); return d
