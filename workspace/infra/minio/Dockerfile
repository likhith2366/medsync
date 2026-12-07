FROM golang:1.24-alpine AS build
ENV CGO_ENABLED=0 GOMAXPROCS=2
RUN go install -p=2 github.com/minio/minio@RELEASE.2025-10-15T17-29-55Z
FROM alpine:3.22
RUN adduser -D -u 1000 minio && mkdir /data && chown minio:minio /data
COPY --from=build /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/
COPY --from=build /go/bin/minio /usr/local/bin/minio
USER minio
EXPOSE 9000 9001
ENTRYPOINT ["minio"]
