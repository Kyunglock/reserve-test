# jar는 scripts/build.sh 가 app/target/app.jar 로 빌드한다.
FROM eclipse-temurin:17-jre
WORKDIR /app
COPY target/app.jar app.jar
ENV JAVA_OPTS="-Xms512m -Xmx512m"
EXPOSE 8080
ENTRYPOINT ["sh", "-c", "exec java $JAVA_OPTS -jar app.jar"]
