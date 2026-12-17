import fcntl, struct, time, subprocess, sys
# RTC_SET_TIME = _IOW('p', 0x0a, struct rtc_time) ; RTC_RD_TIME = _IOR('p', 0x09, struct rtc_time)
RTC_SET_TIME, RTC_RD_TIME = 0x4024700a, 0x80247009
ok = subprocess.run(["timedatectl","show","-p","NTPSynchronized","--value"],capture_output=True,text=True).stdout.strip()
if ok != "yes": sys.exit("system clock not NTP-synced; refusing")
with open("/dev/rtc0","r") as f:
    # wait for a second boundary so the RTC lands on the right second
    t = time.time(); time.sleep(1 - (t % 1)); g = time.gmtime(int(time.time()))
    buf = struct.pack("9i", g.tm_sec, g.tm_min, g.tm_hour, g.tm_mday, g.tm_mon-1, g.tm_year-1900, 0, 0, 0)
    fcntl.ioctl(f, RTC_SET_TIME, buf)
    time.sleep(1.5)
    r = struct.unpack("9i", fcntl.ioctl(f, RTC_RD_TIME, bytes(36)))
    print("rtc  %04d-%02d-%02dT%02d:%02d:%02dZ" % (r[5]+1900, r[4]+1, r[3], r[2], r[1], r[0]))
    print("sys  " + time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
