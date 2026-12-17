# usage: rtpptp.py file.pcap -> RTP (arrival - rtp_ts) minus PTP (Sync arrival - FollowUp origin), ms, mod 1 s of TAI
import struct,sys,statistics
f=open(sys.argv[1],'rb'); gh=f.read(24); nano=struct.unpack('<I',gh[:4])[0]==0xa1b23c4d
WRAP=2**32/48000; rtp=[]; sync={}; fu={}
while True:
    h=f.read(16)
    if len(h)<16: break
    ts,tf,cl,ol=struct.unpack('<IIII',h); d=f.read(cl); t=ts+tf*(1e-9 if nano else 1e-6)
    o=14; ihl=(d[o]&15)*4; u=o+ihl; dport=struct.unpack('>H',d[u+2:u+4])[0]; p=u+8
    if dport==5004:
        rts=struct.unpack('>I',d[p+4:p+8])[0]; rtp.append((t,rts))
    elif dport in (319,320):
        mt=d[p]&15; seq=struct.unpack('>H',d[p+30:p+32])[0]
        if mt==0: sync[seq]=t
        elif mt==8:
            s=int.from_bytes(d[p+34:p+40],'big'); ns=struct.unpack('>I',d[p+40:p+44])[0]; fu[seq]=s+ns*1e-9
offs=[sync[k]-fu[k] for k in sync if k in fu]   # system time - PTP(TAI) time (+path delay)
if not offs: sys.exit("no PTP pairs")
sysoff=statistics.median(offs)
# PTP time at arrival = t - sysoff ; RTP media time = rts/48000 mod WRAP (mediaclk direct=0, TAI epoch)
late=[(((t-sysoff) - r/48000.0) % WRAP) for t,r in rtp]
late=[(x+WRAP/2)%WRAP-WRAP/2 for x in late]
late=sorted(x*1000 for x in late); n=len(late)
print("ptp pairs %d, sys-PTP offset spread %.3f ms; rtp %d"%(len(offs),(max(offs)-min(offs))*1000,n))
for th in (0.5,0.75,1.0): print("  > %.3f ms: %d packets (%.3f%%)"%(th,sum(1 for x in late if x>th),100*sum(1 for x in late if x>th)/n))
print("packet arrival AFTER its RTP timestamp (ms): min %.3f p50 %.3f p99 %.3f max %.3f"%(late[0],late[n//2],late[n*99//100],late[-1]))
