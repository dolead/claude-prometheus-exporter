include project_vars.mk
DOCKER_LOCAL_TAG = $(shell git symbolic-ref -q HEAD | sed 's/refs.heads.//')

build: clean
	poetry build
	docker build . \
		-t $(NAME):$(DOCKER_LOCAL_TAG) --debug \
		--build-arg PROJECT_USER=$(NAME) \
		--build-arg CONF_DIR=$(DOCKER_CONF_DIR) \
		--build-arg EXEC_MODULE_NAME=$(shell echo ${NAME} | sed -e 's/-/_/g')

clean:
	rm -rf dist/
	-docker rmi -f $(NAME):$(DOCKER_LOCAL_TAG)

push: lint build
	docker tag $(NAME):$(DOCKER_LOCAL_TAG) $(USERNAME)/$(NAME):$(TAG)
	docker tag $(NAME):$(DOCKER_LOCAL_TAG) $(USERNAME)/$(NAME):$(shell poetry version --short)
	poetry publish
	docker push $(USERNAME)/$(NAME):$(TAG)
	docker push $(USERNAME)/$(NAME):$(shell poetry version --short)

pep8:
	poetry run pycodestyle --ignore=E126,E127,E128,W503 $(CODE)

mypy:
	poetry run mypy --ignore-missing-imports $(CODE)

pylint:
	poetry run pylint $(CODE) -d I0011,R0901,R0902,R0801,C0111,C0103,C0411,C0415,R0903,R0913,R0914,R0915,R1710,W0613,W0703

lint: pep8 mypy pylint black
	poetry check

black:
	poetry run black --line-length=79 $(CODE)
