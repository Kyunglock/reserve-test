#!/usr/bin/env bash
# 애플리케이션 jar 빌드. 로컬에 Maven 이 없으면 Maven 컨테이너로 빌드한다.
set -euo pipefail
cd "$(dirname "$0")/../app"
if command -v mvn >/dev/null 2>&1; then
  mvn -q -DskipTests package
else
  docker run --rm -v "$PWD":/w -v "$HOME/.m2":/root/.m2 -w /w maven:3.9-eclipse-temurin-17 mvn -q -DskipTests package
fi
ls -la target/app.jar
