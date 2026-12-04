define HELP

Makefile commands:

    help:                   List makefile commands

    lint:                   Run linting commands

    cdk-shell:              Enter CDK environment Docker Image

    manual-cdk-bootstrap:   Bootstrap an account for CDK. Especially for OIDC.

    test:                   Run all PyTest tests

	cluster-test:           Run cluster tests only

	lambda-test:            Run lambda tests only

    run-volume-lambda:      Attempt to execute volume lambda locally

    run-usage-lambda:       Attempt to execute usage report lambda locally

    synth-cluster:          Synth cluster CDK project

    deploy-cluster:         Deploy cluster CDK project

    synth-oidc:             Synth OIDC CDK project

    deploy-oidc:            Deploy OIDC CDK project

    aws-info:               Get AWS account info

    clean:                  Remove .build/ & cdk.out/

endef
export HELP

# work in BASH
SHELL:=/bin/bash

# Get terminal colors
_SUCCESS := "\033[32m%s\033[0m %s\n" # Green text for "printf"
_DANGER := "\033[31m%s\033[0m %s\n" # Red text for "printf"

# Respect pathing
export PWD=$(dir $(realpath $(firstword $(MAKEFILE_LIST))))
PROJECT_DIR := $(if $(CI_PROJECT_DIR),$(CI_PROJECT_DIR:/=),$(PWD:/=/))
BUILD_VOLUME_MANAGEMENT_LAMBDA_DEPS ?= /tmp/.build/volume_management/lambda/python
BUILD_VOLUME_MANAGEMENT_DEV_LAMBDA_DEPS ?= /tmp/.build/volume_management/tests/python
BUILD_USAGE_REPORTS_LAMBDA_DEPS ?= /tmp/.build/usage_reports/lambda/python
BUILD_USAGE_REPORTS_DEV_LAMBDA_DEPS ?= /tmp/.build/usage_reports/tests/python

# These env vars should be defined in either a local or github environment
IMAGE_NAME ?= ghcr.io/asfopensarlab/osl-utils:main
AWS_DEFAULT_PROFILE := $(AWS_DEFAULT_PROFILE)
AWS_REGION ?= us-west-2
IS_PROD ?= false
BUILD_TAG ?= "unknown"

UI_IAM_ROLE := $(UI_IAM_ROLE)

# Extra env var for running volume management lambda
CLUSTER_NAME ?= $(LAB_SHORT_NAME)


.PHONY := all
all: help

.PHONY := help
help:
	@echo "$$HELP"

.PHONY := lint
lint: remove-cdk-out
	echo "Starting Docker Shell..."
	echo ""
	docker run \
	    $$ARCH_OVERRIDE \
		-v "$$(pwd):/code" \
		-it \
		--rm \
		--pull always \
		${IMAGE_NAME} \
		make all || \
		(  echo -e "" && echo  'If docker run fails with "no matching manifest", ' \
		  'try setting ARCH_OVERRIDE: `export ARCH_OVERRIDE=--platform linux/amd64`.' && \
		  echo -e "" && exit -1 ) && \
	echo "### All Linting Passed ###" || \
	echo "⚠️⚠️⚠️ Linting was not successful ⚠️⚠️⚠️"

### CDK Environment
.PHONY := cdk-shell
cdk-shell:
	export AWS_DEFAULT_ACCOUNT=`aws sts get-caller-identity --query 'Account' --output=text` && \
	export AWS_DEFAULT_REGION="${AWS_REGION}" && \
		if [ -z "$$AWS_DEFAULT_ACCOUNT" ]; then echo "⚠️  Can't infer AWS credentials! ⚠️"; fi && \
	mkdir -p /tmp/cdkawscli/cache && \
	docker run --rm -it \
		$$ARCH_OVERRIDE \
		-v ~/.aws/:/root/.aws/:ro \
		-v ${PROJECT_DIR}/:/code/ \
		-e AWS_ACCESS_KEY_ID -e AWS_SECRET_ACCESS_KEY \
		-e AWS_DEFAULT_PROFILE -e AWS_PROFILE \
		-e AWS_DEFAULT_REGION -e AWS_REGION \
		-e AWS_DEFAULT_ACCOUNT \
		-e NODE_DEFINITIONS \
		-e PROFILE_DEFINITIONS \
		-e JUPYTER_HUB_IMAGE_PATH \
		-e JUPYTER_HUB_IMAGE_TAG \
		-e CRYPTNONO_ALERT_EMAIL \
		-e EXECWHACKER_CRON_IMAGE_PATH \
		-e EXECWHACKER_CRON_IMAGE_TAG \
		-e IS_USAGE_REPORTS_ENABLED \
		-e USAGE_REPORTS_CRON_SCHEDULE \
		-e IS_CRYPTNONO_ENABLED \
		-e UI_IAM_ROLE \
		-e ADMIN_USERS \
		-e PORTAL_DOMAINS \
		-e LAB_SHORT_NAME \
		-e VOLUME_CRON_SCHEDULE \
		-e SNAPSHOT_WARNING_DAYS \
		-e SNAPSHOT_GRACEPERIOD_DAYS \
		-e DAYS_TILL_VOLUME_DELETION \
		-e DAYS_TILL_SNAPSHOT_DELETION \
		-e AZ_LETTER \
		-e AWS_CLI_PATH \
		-e CLUSTER_NAME \
		-e SSO_SECRET_ARN \
		-e BUILD_TAG \
		-w /code/ \
		--pull always \
		${IMAGE_NAME} || \
		(  echo -e "" && echo  'If docker run fails with "no matching manifest", ' \
		  'try setting ARCH_OVERRIDE: `export ARCH_OVERRIDE=--platform linux/amd64`.' && \
		  echo -e "" )

.PHONY := manual-cdk-bootstrap
manual-cdk-bootstrap:
	export AWS_DEFAULT_ACCOUNT=`aws sts get-caller-identity --query 'Account' --output=text` && \
	export AWS_DEFAULT_REGION="${AWS_REGION}" && \
	if [ -z "${AWS_DEFAULT_PROFILE}" ]; then echo "AWS_DEFAULT_PROFILE is not set"; fi && \
	if [ -z "$$AWS_DEFAULT_ACCOUNT" ]; then echo "⚠️  Can't infer AWS credentials from AWS_DEFAULT_ACCOUNT! ⚠️" && exit; fi && \
	echo "Make sure we bootstrap credentials manually once per AWS account" && \
	read -p "Are you sure? [y/N] " ans && ans=$${ans:-N} && \
	if [ $${ans} = y ] || [ $${ans} = Y ]; then \
		printf $(_SUCCESS) "Running: \`cdk bootstrap aws://$$AWS_DEFAULT_ACCOUNT/$$AWS_DEFAULT_REGION\`..." && \
		cdk bootstrap aws://$$AWS_DEFAULT_ACCOUNT/$$AWS_DEFAULT_REGION --public-access-block-configuration false ; \
	else \
		printf $(_DANGER) "Aborted" ; \
	fi

.PHONY := install-reqs
install-reqs:
	echo "Installing CDK Build Deps" && \
    mkdir -p /tmp/.build/ && \
    pip freeze > /tmp/.build/installed && \
    ( ( cat cluster-cdk/requirements.txt | \
    	grep -v "^#" | \
    	cut -d'=' -f1 | \
    	xargs -I{} grep -q {} /tmp/.build/installed && \
	  echo "All build modules exists" ) || \
	  ( echo "Installing cluster-cdk/requirements.txt" && \
		pip install -r cluster-cdk/requirements.txt ) )

.PHONY := bundle-lambda-deps
bundle-lambda-deps:
	echo "Checking if ${BUILD_VOLUME_MANAGEMENT_LAMBDA_DEPS} exists..." && \
	if [[ ! -d ${BUILD_VOLUME_MANAGEMENT_LAMBDA_DEPS} ]]; then \
		mkdir -p ${BUILD_VOLUME_MANAGEMENT_LAMBDA_DEPS} && \
		pip install \
			-r cluster-cdk/cluster_cdk/lambdas/volume_management/requirements.txt \
			--platform manylinux2014_x86_64 \
			--python-version 3.13 \
			--only-binary=:all: \
			-t ${BUILD_VOLUME_MANAGEMENT_LAMBDA_DEPS} \
			--upgrade ; \
	else \
		echo "Skipping deps bundled in ${BUILD_VOLUME_MANAGEMENT_LAMBDA_DEPS}. Remove to rebuild."; \
	fi && \
	echo "Checking if ${BUILD_USAGE_REPORTS_LAMBDA_DEPS} exists..." && \
	if [[ ! -d ${BUILD_USAGE_REPORTS_LAMBDA_DEPS} ]]; then \
		mkdir -p ${BUILD_USAGE_REPORTS_LAMBDA_DEPS} && \
		pip install \
			-r cluster-cdk/cluster_cdk/lambdas/usage_reports/requirements.txt \
			--platform manylinux2014_x86_64 \
			--python-version 3.13 \
			--only-binary=:all: \
			-t ${BUILD_USAGE_REPORTS_LAMBDA_DEPS} \
			--upgrade ; \
	else \
		echo "Skipping deps bundled in ${BUILD_USAGE_REPORTS_LAMBDA_DEPS}. Remove to rebuild."; \
	fi

.PHONY := bundle-dev-lambda-deps
bundle-dev-lambda-deps:
	echo "Checking if ${BUILD_VOLUME_MANAGEMENT_DEV_LAMBDA_DEPS} exists..." && \
	if [[ ! -d ${BUILD_VOLUME_MANAGEMENT_DEV_LAMBDA_DEPS} ]]; then \
		mkdir -p ${BUILD_VOLUME_MANAGEMENT_DEV_LAMBDA_DEPS} && \
		pip install \
			-r cluster-cdk/requirements-dev.txt \
			--platform manylinux2014_x86_64 \
			--python-version 3.13 \
			--only-binary=:all: \
			-t ${BUILD_VOLUME_MANAGEMENT_DEV_LAMBDA_DEPS} \
			--upgrade ; \
	else \
		echo "Skipping deps bundled in ${BUILD_VOLUME_MANAGEMENT_DEV_LAMBDA_DEPS}. Remove to rebuild."; \
	fi && \
	echo "Checking if ${BUILD_USAGE_REPORTS_DEV_LAMBDA_DEPS} exists..." && \
	if [[ ! -d ${BUILD_USAGE_REPORTS_DEV_LAMBDA_DEPS} ]]; then \
		mkdir -p ${BUILD_USAGE_REPORTS_DEV_LAMBDA_DEPS} && \
		pip install \
			-r cluster-cdk/requirements-dev.txt \
			--platform manylinux2014_x86_64 \
			--python-version 3.13 \
			--only-binary=:all: \
			-t ${BUILD_USAGE_REPORTS_DEV_LAMBDA_DEPS} \
			--upgrade ; \
	else \
		echo "Skipping deps bundled in ${BUILD_USAGE_REPORTS_DEV_LAMBDA_DEPS}. Remove to rebuild."; \
	fi

.PHONY := run-volume-lambda
run-volume-lambda: bundle-lambda-deps
	export PYTHONPATH="${BUILD_VOLUME_MANAGEMENT_LAMBDA_DEPS}:$${PYTHONPATH}" && \
	export CLUSTER_NAME="${CLUSTER_NAME}" && \
	python3 cluster-cdk/cluster_cdk/lambdas/volume_management/volume_management.py

.PHONY := run-usage-lambda
run-usage-lambda: bundle-lambda-deps
	export PYTHONPATH="${BUILD_USAGE_REPORTS_LAMBDA_DEPS}:$${PYTHONPATH}" && \
	export CLUSTER_NAME="${CLUSTER_NAME}" && \
	python3 cluster-cdk/cluster_cdk/lambdas/usage_reports/usage_reports.py

.PHONY := test
test: cluster-test lambda-test

.PHONY := cluster-test
cluster-test: remove-cdk-out validate-env install-reqs
	@echo "NOT IMPLEMENTED. Running tests for Cluster (${LAB_SHORT_NAME})"

.PHONY := lambda-test
lambda-test: remove-cdk-out bundle-lambda-deps bundle-dev-lambda-deps
	@echo "Running lambda tests for Cluster (${LAB_SHORT_NAME})"
	PYTHONPATH="${BUILD_VOLUME_MANAGEMENT_DEV_LAMBDA_DEPS}:${BUILD_VOLUME_MANAGEMENT_LAMBDA_DEPS}:$${PYTHONPATH}" \
	pytest --log-cli-level=INFO -s -v ./cluster-cdk/cluster_cdk/lambdas/volume_management/ && \
	PYTHONPATH="${BUILD_USAGE_REPORTS_DEV_LAMBDA_DEPS}:${BUILD_USAGE_REPORTS_LAMBDA_DEPS}:$${PYTHONPATH}" \
	pytest --log-cli-level=INFO -s -v ./cluster-cdk/cluster_cdk/lambdas/usage_reports/

.PHONY := validate-env
validate-env:
	@echo "Validating environment variables"
	cd ./cluster-cdk/cluster_cdk && python validate_env.py

.PHONY := synth-cluster
synth-cluster: validate-env install-reqs bundle-lambda-deps
	@echo "Synthesizing ${LAB_SHORT_NAME}/cluster-cdk"
	cd ./cluster-cdk && cdk synth

.PHONY := deploy-cluster
deploy-cluster: validate-env install-reqs bundle-lambda-deps
	@echo "Deploying ${LAB_SHORT_NAME}/cluster-cdk"
	cd ./cluster-cdk && cdk --require-approval never deploy

.PHONY := destroy-cluster
destroy-cluster:
	@echo "Destroying ${LAB_SHORT_NAME}/cluster-cdk"
	cd ./cluster-cdk && cdk destroy --force --all

.PHONY := remove-cdk-out
remove-cdk-out:
	find . -name "cdk.out" | xargs -n 1 rm -rf

.PHONY := clean
clean:
	rm -rf /tmp/.build/ && \
	rm -rf ./cluster-cdk/cdk.out/

.PHONY := synth-oidc
synth-oidc:
	@echo "Synthesizing ${LAB_SHORT_NAME}/oidc-cdk"
	cd ./oidc-cdk && cdk synth

.PHONY := deploy-oidc
deploy-oidc:
	@echo "Deploying ${LAB_SHORT_NAME}/oidc-cdk"
	cd ./oidc-cdk && cdk --require-approval never deploy

.PHONY := aws-info
aws-info:
	@echo -n "AWS User: "
	@aws sts get-caller-identity \
		--query "$${query:-Arn}" \
		--output text
	@echo "AWS Default Region: $$AWS_DEFAULT_REGION"
	@echo "AWS Default Profile: $$AWS_DEFAULT_PROFILE"
