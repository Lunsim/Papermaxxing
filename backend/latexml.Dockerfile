# Build locally: docker build -t papermaxxing-latexml:local - < latexml.Dockerfile
FROM debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends latexml texlive-latex-base ghostscript imagemagick libimage-magick-perl fonts-dejavu-core && rm -rf /var/lib/apt/lists/*
ENV HOME=/tmp
USER 65534:65534
