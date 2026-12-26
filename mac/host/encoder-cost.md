# Mac encoder cost with synthetic windows

These results cover the host’s video and packet code on Apple M5 Max.
They exclude drawing, screen capture, application discovery, network
I/O, decoding and presentation. The process CPU figure excludes work
in other processes, GPU time and media engine utilization. It cannot
predict battery use.

## Active windows

Each row ran in a fresh process. After two seconds of warmup, every
stream received a target of 30 frames per second for 55 seconds. Cases
ran sequentially. A moving caret changes a few pixels of a static
pattern. Scrolling moves the whole pattern 11 pixels per tick through
an eight-frame loop. Neither measures arbitrary camera footage.

CPU is user plus system time, with 100% equal to one core. MiB is the
largest sampled process physical footprint above the baseline taken
after allocating the eight shared BGRA fixture surfaces. This includes
the harness and packet buffers. It excludes the fixture bank and says
nothing about the actual ScreenCaptureKit surface pool. Frames/s is
mean delivered rate per stream. Latency is pooled across delivered
pictures, from acceptance by the frame pump to the first instruction
of the output callback for a fully framed picture. It includes waiting
behind an earlier encode. Mbps is aggregate framed data.

| Pixels | Streams | Change | CPU % | MiB | Frames/s | Median ms | p95 ms | Mbps |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1280×800 | 1 | caret | 1.45 | 11 | 30 | 4.56 | 6.23 | 0.18 |
| 1280×800 | 1 | scroll | 1.67 | 11 | 30 | 4.94 | 6.27 | 7.51 |
| 2560×1440 | 1 | caret | 1.79 | 20 | 30 | 8.22 | 8.37 | 0.57 |
| 2560×1440 | 1 | scroll | 1.88 | 20 | 30 | 8.24 | 8.41 | 7.34 |
| 1280×800 | 4 | caret | 4.62 | 22 | 30 | 5.90 | 9.51 | 0.73 |
| 1280×800 | 4 | scroll | 5.00 | 23 | 30 | 5.93 | 8.83 | 30.03 |
| 2560×1440 | 4 | caret | 5.35 | 58 | 30 | 9.33 | 14.97 | 2.28 |
| 2560×1440 | 4 | scroll | 5.48 | 57 | 30 | 9.43 | 14.99 | 29.33 |
| 1280×800 | 8 | caret | 10.44 | 34 | 30 | 7.37 | 10.50 | 1.46 |
| 1280×800 | 8 | scroll | 10.37 | 36 | 30 | 7.78 | 13.77 | 60.07 |
| 2560×1440 | 8 | caret | 11.10 | 104 | 30 | 17.66 | 28.34 | 4.58 |
| 2560×1440 | 8 | scroll | 11.29 | 103 | 30 | 17.65 | 28.47 | 58.64 |

Every stream delivered 1,650 pictures in the measured interval. At
eight 2560×1440 streams the 95th percentile was about 28 ms against a
33.3 ms frame interval. There is less time to spare than with four
streams. Startup can be slower. The first two seconds of that scrolling
case reached 35 ms at p95. The loop repeats, so use the packet rates to
compare the patterns. Other videos can have different bitrates.
The measurements preceded the retry-delay fix. No active case needed a
replacement encoder or a resolution change.

## Unchanged and paused windows

An independent case at each size starts eight streams and lets them
settle. For 28 seconds no new complete frame arrives. Then the harness
sends LIVE 0 to every window, waits 250 ms and measures another 28 seconds.
Only timeout checks at 4 Hz and sampling run in these intervals.

| Pixels | State | CPU % | MiB | Pictures |
| --- | --- | ---: | ---: | ---: |
| 1280×800 | still | 0.07 | 35 | 0 |
| 1280×800 | paused | 0.05 | 8 | 0 |
| 2560×1440 | still | 0.07 | 104 | 0 |
| 2560×1440 | paused | 0.06 | 11 | 0 |

In a real host a still window keeps its capture stream, cached frame
for REDRAW and encoder. LIVE 0 resets the frame pump and stops capture.
The app connection, window discovery, eligibility checks and keepalives
can continue in both states. Real capture may submit additional complete
frames even with no apparent changes.

## One shared slow connection

At 2560×1440 a caret alone produced 21 fps with an estimated p95 arrival
of 84 ms. Adding seven scrolling windows reduced the caret to 5.86 fps
and raised p95 to 389 ms. Each scrolling window produced 5.71–5.80 fps,
with a pooled p95 of 400 ms. The eight streams submitted 9.61 Mbps.
Two picture credits per window allow up to sixteen pictures in flight.
The active window waits behind the others in the same output queue.
The viewer already sends LIVE 0 for windows it cannot see. If a slow
connection still delays typing, try limiting each visible background
window to one picture credit while keeping two for the active window.

The link simulation uses the actual packet sizes and order, one 10 Mbps
FIFO, 40 ms propagation each way and SHOWN on arrival. Latency is from
frame acceptance to modeled arrival. Frame rates count pictures submitted
to the link. There is no real socket, loss, protocol overhead, decode or
display delay. As in the active tests, two seconds of warmup precede
the measurement. Queued data from startup can still delay later packets.

## Capacity and recovery

A separate short test explicitly [required hardware encoding](https://developer.apple.com/documentation/videotoolbox/kvtvideoencoderspecification_requirehardwareacceleratedvideoencoder)
and delivered 960 pictures in four measured seconds with eight concurrent
2560×1440 sessions. This establishes capacity for at least eight in that
test. It gives no universal ceiling. The regular runs use the host’s own
low-latency settings. The direct hardware-status property was unavailable
for this encoder. The hardware-required run and normal runs reported the
same VideoToolbox encoder ID.

Each stream has one encode in progress, one latest input and two picture
credits. When the encoder falls behind, newer frames replace pending
input. If VideoToolbox reports [temporary unavailability](https://developer.apple.com/documentation/videotoolbox/kvtvideoencodernotavailablenowerr),
the viewer keeps its last picture. The host sends one notice, releases
the encoder and retries with the newest frame after 100 ms, then doubles
the interval up to two seconds. Recovery forces a keyframe at the same
resolution. Pausing or retiring a stream clears its pending work. The
host does not estimate machine load or apply a global rate limit.

Other errors retain their existing behavior. Three seconds of continuous
drops or a three-second encode timeout count as a failure. The host
rebuilds once, then retries at fewer pixels. Repeated failure at the
smallest size ends that stream. If all encoder slots remain occupied,
a waiting window can stay frozen. Only if that becomes a problem,
consider releasing an idle encoder and forcing a keyframe on resume.

## Reproduce

From `mac/host`, build the headless executable with `make build/encoder-cost`.
Run one case at a time.

```sh
build/encoder-cost 4 1280 caret 55
build/encoder-cost 8 2560 scroll 55
build/encoder-cost 8 2560 idle 28
build/encoder-cost 1 2560 link 18
build/encoder-cost 8 2560 link 35
build/encoder-cost 8 2560 scroll 4 --hardware
```

Choose 1, 4 or 8 streams, width 1280 or 2560, then the pattern and
number of seconds. For idle the duration applies to each phase. Skip
the first line of timing data, which describes warmup. The test uses
the real frame pump, H.264 encoder, Annex B converter, window credit
and wire framing. Outside link mode, the sink acknowledges each picture immediately.
It saves no frames.

During a later supervised session, compare the same windows active,
still and paused in Activity Monitor. Track Qoo Mac Host and WindowServer
CPU and memory separately. Check delivered frame rate, long gaps and
recovery on resume. Capture callbacks, complete-frame frequency, capture
to packet latency and surface memory would need separate instrumentation.
Avoid collecting app titles or image content.
