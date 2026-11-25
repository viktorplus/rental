#!/bin/bash

set -e
mysql -u root -p"${MYSQL_ROOT_PASSWORD}" <<-SQL
    GRANT ALL PRIVILEGES ON \`test_${MYSQL_DATABASE}\`.* TO '${MYSQL_USER}'@'%';
SQL