# What qoo's widgets need on top of qoo's own image: a small JavaScript engine, a set of
# icons and a typeface. All three are fetched once, at a fixed version, and checked.
FROM qoo-dev AS parts
ADD --checksum=sha256:755a7a2f1c432402e31d7b7e903be09ce30d73a3be6ed4c9f219e1c0621946c7 \
    https://github.com/quickjs-ng/quickjs/releases/download/v0.19.0/quickjs-amalgam.zip /in/quickjs.zip
ADD --checksum=sha256:8edd21cb435024f3d3065ccfef72221c1d8a8a33014fda136c27cbd05ff7056c \
    https://github.com/lucide-icons/lucide/releases/download/1.96.0/lucide-icons-1.96.0.zip /in/lucide.zip
ADD --checksum=sha256:9883fdd4a49d4fb66bd8177ba6625ef9a64aa45899767dde3d36aa425756b11e \
    https://github.com/rsms/inter/releases/download/v4.1/Inter-4.1.zip /in/inter.zip
COPY tools/icons.py /in/
RUN mkdir -p /q /l /i /out/include /out/lib /out/share \
    && python3 -I -m zipfile -e /in/quickjs.zip /q \
    && python3 -I -m zipfile -e /in/lucide.zip /l \
    && python3 -I -m zipfile -e /in/inter.zip /i \
    && cc -O2 -g -fPIC -D_GNU_SOURCE -DNDEBUG -funsigned-char -w -c /q/quickjs-amalgam.c -o /q/qjs.o \
    && ar rcs /out/lib/libqjs.a /q/qjs.o && cp /q/quickjs.h /out/include/ \
    && python3 -I /in/icons.py /l /out/share/icons.txt \
    && cp /i/InterVariable.ttf /out/share/ && cp /i/LICENSE.txt /out/share/Inter-LICENSE.txt

FROM qoo-dev
ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends libwebp-dev \
    && rm -rf /var/lib/apt/lists/*
COPY --from=parts /out /opt/qoo-widgets
