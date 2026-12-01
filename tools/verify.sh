#!/usr/bin/env bash
#
# Copyright CIB software GmbH and/or licensed to CIB software GmbH
# under one or more contributor license agreements. See the NOTICE file
# distributed with this work for additional information regarding copyright
# ownership. CIB software licenses this file to you under the Apache License,
# Version 2.0; you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# Verifies the recipe on the example project of this repository:
#   1. builds the example as it is (Operaton),
#   2. runs the recipe on a copy of it, with the recipe file of this repository as local configLocation,
#   3. builds the migrated copy (CIB seven) with its test,
#   4. lists every remaining "operaton" in the migrated copy.
# The rewrite-maven-plugin version is the one of the example's pom.xml.
set -euo pipefail

repo=$(cd "$(dirname "$0")/.." && pwd)
recipe="$repo/replace-operaton-with-cibseven.yml"
plugin_version=$(sed -n '/<artifactId>rewrite-maven-plugin<\/artifactId>/{n;s/.*<version>\(.*\)<\/version>.*/\1/p;}' "$repo/pom.xml")
work=$(mktemp -d)

echo "== 1. build the example on Operaton"
(cd "$repo" && mvn -B -q -ntp verify)

echo "== 2. run org.cibseven.ReplaceOperatonWithCIBSeven (rewrite-maven-plugin $plugin_version) on a copy in $work"
# The example's pom.xml configures configLocation as ${project.basedir}/replace-operaton-with-cibseven.yml,
# which takes precedence over -Drewrite.configLocation: the recipe file goes next to the copied pom.xml and is
# deleted after the run, as described under "Clean up" in the README.
cp -r "$repo/pom.xml" "$repo/src" "$work/"
cp "$recipe" "$work/"
(cd "$work" && mvn -B -q -ntp "org.openrewrite.maven:rewrite-maven-plugin:$plugin_version:run")
rm "$work/replace-operaton-with-cibseven.yml"

echo "== 3. build the migrated copy on CIB seven"
(cd "$work" && mvn -B -q -ntp verify)

echo "== 4. remaining occurrences of 'operaton' in the migrated copy"
(cd "$work" && grep -rni operaton --exclude-dir=target . || echo "none")

echo "migrated copy: $work"
