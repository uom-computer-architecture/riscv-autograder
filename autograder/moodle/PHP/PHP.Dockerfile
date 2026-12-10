# Adapted from trampgeek/docker_moodle_coderunner's reference PHP.Dockerfile
# (https://github.com/trampgeek/docker_moodle_coderunner), which is itself
# the reference deployment recipe for Moodle + CodeRunner + Jobe testing.
FROM php:8.1-fpm

RUN apt-get update && apt-get install -y --no-install-recommends \
      git unzip \
      zlib1g-dev libpng-dev curl libicu-dev libxml2-dev g++ libxslt-dev libzip-dev zip \
    && docker-php-ext-install mysqli pdo pdo_mysql gettext zip gd intl soap opcache xsl \
    && docker-php-ext-enable mysqli pdo pdo_mysql gd intl soap opcache xsl \
    && rm -rf /var/lib/apt/lists/*
