import struct,sys,statistics
def load(fn):
    f=open(fn,'rb'); f.read(24); rtp=[]; sync={}; fu={}
    while True:
        h=f.read(16)
        if len(h)<16: break
        ts,tf,cl,ol=struct.unpack('<IIII',h); d=f.read(cl); t=ts+tf*1e-9
        o=14; ihl=(d[o]&15)*4; u=o+ihl; dport=struct.unpack('>H',d[u+2:u+4])[0]; p=u+8
        if dport==5004: rtp.append((t,struct.unpack('>I',d[p+4:p+8])[0]))
        elif dport in (319,320):
            mt=d[p]&15; seq=struct.unpack('>H',d[p+30:p+32])[0]
            if mt==0: sync[seq]=t
            elif mt==8: fu[seq]=int.from_bytes(d[p+34:p+40],'big')+struct.unpack('>I',d[p+40:p+44])[0]*1e-9
    offs=sorted(sync[k]-fu[k] for k in sync if k in fu); so=statistics.median(offs)
    W=2**32/48000
    L=[((((t-so)-r/48000)%W)+W/2)%W-W/2 for t,r in rtp]
    return [x*1000 for x in L],[ (x-so)*1e3 for x in offs],[t for t,r in rtp]
for fn in sys.argv[1:]:
    L,O,T=load(fn); n=len(L)
    print(fn.split('/')[-1], "sync-offset dev p50/p99/max ms: %.3f %.3f %.3f"%(sorted(O)[len(O)//2],sorted(O)[len(O)*99//100],max(O)))
    for th in (1.0,1.2,1.5,2,3,5): print("   >%.1f ms: %d"%(th,sum(1 for x in L if x>th)))
    # bursts: events where lateness >1.0 grouped within 5 ms
    ev=[];last=-1
    for t,x in zip(T,L):
        if x>1.0:
            if t-last>0.005: ev.append([t,x])
            else: ev[-1][1]=max(ev[-1][1],x)
            last=t
    print("   late episodes (>1 ms): %d, per min %.1f; worst: %s"%(len(ev),len(ev)/((T[-1]-T[0])/60),", ".join("%.2f"%e[1] for e in sorted(ev,key=lambda e:-e[1])[:6])))
