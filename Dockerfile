# Both images are pinned by digest, which is a checksum of their content.
FROM restic/restic:0.20.0@sha256:93999df80d4ac6cb148e82d2ef1fe6a81996f17ff535e772723538211b31555a AS restic

FROM python:3.14.11-alpine3.25@sha256:9d944bbbe74e157fd2489f44c5217fdf29c5edde90a11f1a99626570ae0ce193
COPY --from=restic /usr/bin/restic /usr/local/bin/restic
WORKDIR /app
COPY restore_drill/ restore_drill/
# Numbers, not names, so Kubernetes can tell that this is not root.
USER 10001:10001
ENTRYPOINT ["python", "-m", "restore_drill"]
CMD ["run"]
