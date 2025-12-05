FROM python:3.13-slim

ARG PROJECT_USER
ARG CONF_DIR
ARG EXEC_MODULE_NAME

COPY ./dist/*.whl /opt/
RUN useradd ${PROJECT_USER} --create-home --shell /bin/bash --home-dir /opt --user-group \
    && mkdir ${CONF_DIR} \
    && echo "#!/bin/sh\npython3 -m ${EXEC_MODULE_NAME}" > /opt/run.sh \
    && chown ${PROJECT_USER}:${PROJECT_USER} ${CONF_DIR} /opt /opt/run.sh \
    && chmod a+x /opt/run.sh \
    && pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir /opt/*.whl \
    && rm /opt/*.whl
USER ${PROJECT_USER}
WORKDIR /opt

VOLUME "${CONF_DIR}"
EXPOSE 9100

CMD ["/opt/run.sh"]
