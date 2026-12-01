# operaton-migration

An [OpenRewrite](https://docs.openrewrite.org/) recipe, `org.cibseven.ReplaceOperatonWithCIBSeven`, that migrates a
Maven project from Operaton to CIB seven. It is the counterpart of
[cibseven-migration](https://github.com/cibseven/cibseven-migration), which migrates from Camunda.

## Scope

- Operaton 2.x -> CIB seven 3.0.0. Every mapping was generated from, and checked against, the sources of
  Operaton 2.2.2 and CIB seven 3.0.0. Both are on Spring Framework 7 and Spring Boot 4.1; the recipe does not
  change Spring or Spring Boot versions.
- While this repository is private, download
  [replace-operaton-with-cibseven.yml](replace-operaton-with-cibseven.yml) and pass it as a local
  `configLocation`. The URL `https://cibseven.github.io/operaton-migration/replace-operaton-with-cibseven.yml`
  only works once the repository is public and GitHub Pages is enabled.
- rewrite-maven-plugin 6.46.1 is the newest version on Maven Central and the one this recipe was verified with.
  Later versions are published only to the Code Genome Project repository, which needs a login token.

## Command line

```bash
mvn -U org.openrewrite.maven:rewrite-maven-plugin:6.46.1:run -Drewrite.configLocation=/path/to/replace-operaton-with-cibseven.yml -Drewrite.activeRecipes=org.cibseven.ReplaceOperatonWithCIBSeven
```

## Pom File

add this to your maven pom.xml:
```xml
  <build>
    <pluginManagement>
      <plugins>
        <plugin>
          <groupId>org.openrewrite.maven</groupId>
          <artifactId>rewrite-maven-plugin</artifactId>
          <version>6.46.1</version>
          <configuration>
            <configLocation>
              /path/to/replace-operaton-with-cibseven.yml
            </configLocation>
            <activeRecipes>
              <recipe>org.cibseven.ReplaceOperatonWithCIBSeven</recipe>
            </activeRecipes>
          </configuration>
        </plugin>
      </plugins>
    </pluginManagement>
  </build>
```

run
```bash
mvn rewrite:run
```

No `plainTextMasks` are needed. The plugin has no parser for `*.bpmn`, `*.dmn` and `*.cmmn`, so they are read
by its fallback, the plain text parser, which takes every file that is not binary. The recipe's text
replacements therefore reach them with the default settings. This was checked by running the recipe with 6.46.1
(OpenRewrite 8.89.0) and in the sources of 6.67.0 (OpenRewrite 8.109.0), which behave the same.

## What the recipe changes

The recipe runs these steps in this order. [tools/mapping-report.md](tools/mapping-report.md) lists every entry,
and everything that has no counterpart.

| Step | What | Entries |
|---|---|---|
| a) | Maven properties `operaton.version` -> `cibseven.version` and `version.operaton` -> `version.cibseven`, set to 3.0.0 | 2 renames, 2 values |
| b) | Maven coordinates of 95 Operaton modules (managed and plain dependencies): `org.operaton.*` -> `org.cibseven.*`, `operaton-*` -> `cibseven-*`, with the exceptions below | 190 |
| c) | Constants `OPERATON_*` -> `CAMUNDA_*` (`ReplaceConstantWithAnotherConstant`) | 164 |
| d) | Methods with `Operaton`/`operaton` in their name -> `Camunda`/`camunda` (`ChangeMethodName`, `matchOverrides: true`) | 339 |
| d) | Methods that Operaton renamed and still has, deprecated, under their CIB seven name: `copy()` -> `clone()` (`ModelInstance` and its BPMN, CMMN and DMN subtypes), `Font.setUnderline` -> `SetUnderline`, `ParseException.getResourceReports()` -> `getResorceReports()`, `HalResource.getLinks()` -> `get_links()`, `HalResource.getEmbedded()` -> `get_embedded()` | 8 |
| e) | Types `OperatonX` -> `CamundaX`, package segment `operaton` -> `cibseven` (`ChangeType`) | 151 |
| f) | Packages: 6 renamed packages first, then `org.operaton` -> `org.cibseven` (recursive) | 7 |
| g) | Text: BPMN/DMN/CMMN namespaces and prefixes, renamed types and `org.operaton` in XML, YAML, properties, service and model files, `operaton.bpm` -> `camunda.bpm` in Spring Boot configuration | 165 |
| g) | Files: `operaton.cfg.xml` -> `camunda.cfg.xml`, 9 `META-INF/services/org.operaton.*` files | 10 |

Exceptions to the naming rule in step b):

- `org.operaton.bpm.jakartaee` -> `org.cibseven.bpm.javaee` (`ejb-client`, `ejb-service`, `jobexecutor-ra`, `jobexecutor-rar`)
- `operaton-bpm-spring-boot-starter-test-junit5` -> `cibseven-bpm-spring-boot-starter-test`
- `operaton-bpm-spring-boot-starter-webapp-neo(-core)` -> `cibseven-bpm-spring-boot-starter-webapp(-core)`, the Webclient

In CIB seven 3.0.0 the plain starters and `cibseven-engine-spring` are the Spring Boot 4 / Spring 7 artifacts. The
`-4` and `-7` artifacts are relocation POMs; the recipe never maps to them.

The packages renamed in step f) are `...model.bpmn.instance.operaton`, `...model.bpmn.impl.instance.operaton`,
`...model.cmmn.instance.operaton` and `...model.cmmn.impl.instance.operaton` (-> `...cibseven`), and the REST HAL
packages `org.operaton.bpm.engine.rest.hal.casedefinition` and `.processdefinition`, which are
`caseDefinition` and `processDefinition` in CIB seven.

## Example

The project in this repository (`pom.xml`, `src/`) is the loanApproval example on Operaton 2.2.2: `operaton-bom`,
`org.operaton` imports, a BPMN file in the Operaton namespace with `operaton:historyTimeToLive` and
`operaton:delegateExpression`, a Jakarta `web.xml`, a fluent model built with `operatonAsyncBefore()`, an
`application.yml` with `operaton.bpm.*` entries and a test that runs both processes.
[tools/verify.sh](tools/verify.sh) builds it, runs the recipe on a copy, builds the copy against CIB seven 3.0.0
with its test and lists what is left of "operaton".

## Making changes

You can download [replace-operaton-with-cibseven.yml](replace-operaton-with-cibseven.yml) into root dir of your project
change configuration:
<configLocation>${project.basedir}/replace-operaton-with-cibseven.yml</configLocation>
do the changes you need and run it localy

The recipe file is a YAML file, so a run also replaces `org.operaton` in it when it lies inside the project.

The recipe is generated. To regenerate it, for example for newer versions, check out both source trees and run
[tools/generate_recipe.py](tools/generate_recipe.py) (Python 3, no other dependencies). It rewrites the recipe
and [tools/mapping-report.md](tools/mapping-report.md):

```bash
git clone --depth 1 --filter=blob:none --branch v2.2.2 https://github.com/operaton/operaton.git /tmp/operaton
git clone --depth 1 --filter=blob:none --branch v3.0.0 https://github.com/cibseven/cibseven.git /tmp/cibseven
python3 tools/generate_recipe.py --operaton /tmp/operaton --cibseven /tmp/cibseven
tools/verify.sh
```

## Beyond the code

The recipe changes source files. These points concern the database, deployed definitions and configuration
data. They were checked against the sources of both versions and, where marked, by running both engines on one
H2 database.

### Database schema

For all seven databases (DB2, H2, MariaDB, MS SQL Server, MySQL, Oracle, PostgreSQL), the create scripts of
Operaton 2.2.2 and CIB seven 3.0.0 have the same 49 tables with the same columns and column definitions, the
same constraints and the same `ACT_GE_PROPERTY` rows. CIB seven 3.0 adds two indexes,
`ACT_IDX_TASK_PARENT_TASK_ID` and `ACT_IDX_HI_JOB_LOG_DEPLOYMENT`, with `<db>_engine_2.2_to_3.0.sql`. On MS SQL
Server it adds only `ACT_IDX_HI_JOB_LOG_DEPLOYMENT`.

### Database upgrade

- A database created by Operaton 2.2.2 has the `ACT_GE_SCHEMA_LOG` row `'0'` with version `'7.25.0'`. A database
  that Operaton upgraded from Camunda 7.24 also has the row `'1400'` with version `'7.25.0'`, written by
  Operaton's `<db>_engine_7.24_to_7.25.sql`.
- CIB seven's `<db>_engine_7.24_to_2.1.sql` contains nothing but the row `'1400'` (version `'2.1.0'`), so it
  fails with a primary key violation on such a database.
- CIB seven's `<db>_engine_2.1_to_2.2.sql` changes no engine (`ACT_*`) table; its only engine statement is the
  row `'1500'`. It does, however, create the nine optional Webclient tables (`MOD_*`, `CHAT_MESSAGES`).
- So run only `<db>_engine_2.2_to_3.0.sql`. If you need the Webclient tables (`webclientExtensionsEnabled`), run
  the create script `<db>_extensions_3.0.0.sql` as well (in the engine jar:
  `org/cibseven/bpm/engine/db/create/activiti.<db>.create.extensions.sql`), or let the engine create them with
  `databaseSchemaUpdate=true`. Do not run `<db>_extensions_2.2_to_3.0.sql`: it alters `CHAT_MESSAGES`,
  `MOD_FORMS`, `MOD_PROCESSES_DIAGRAMS` and `MOD_REVINFO`, which only a CIB seven 2.2 database has.

The statements above hold for all seven databases (compared script by script). On H2, CIB seven 3.0.0 started with
`databaseSchemaUpdate=false` on a database created by Operaton 2.2.2 after only `h2_engine_2.2_to_3.0.sql`, and
continued the process instance that Operaton had started.

### Liquibase

Operaton ships its changelog as `org/operaton/bpm/engine/db/liquibase/operaton-changelog.xml`, CIB seven as
`org/cibseven/bpm/engine/db/liquibase/camunda-changelog.xml`. Liquibase identifies changeSets by their file, so
CIB seven's changelog sees all of its changeSets as new on an Operaton database. Its Camunda changeSets check
`ACT_GE_SCHEMA_LOG` first and are skipped, but its own changeSets `7.24-to-2.1`, `2.1-to-2.2` and `2.2-to-3.0`
have no such check: `7.24-to-2.1` fails where the row `'1400'` exists, and `2.1-to-2.2` creates the Webclient
tables. Upgrade the schema as described above, and then mark the CIB seven changelog as applied
(`liquibase changelog-sync`) before you use it for later CIB seven upgrades. This was derived from the
changelogs; it was not run with Liquibase.

### Deployed process definitions

CIB seven's BPMN parser accepts the camunda namespace and the legacy activiti namespace only
(`new Namespace(CAMUNDA_BPMN_EXTENSIONS_NS, ACTIVITI_BPMN_EXTENSIONS_NS)`; a `Namespace` has a single alternative
URI), and its BPMN, CMMN and DMN model APIs do not know the Operaton namespaces. Definitions that Operaton deployed
with the operaton namespace lose their extension attributes when CIB seven parses them, which it does on first
use after a start. The recipe only fixes the files in your project.

On H2, a running instance whose definition has a service task with `operaton:expression` failed in CIB seven
with `ENGINE-09005 Could not parse BPMN process ... One of the attributes 'class', 'delegateExpression', 'type',
or 'expression' is mandatory on serviceTask`. CIB seven cannot migrate such an instance either, because a
migration plan needs the source definition.

So redeploy and migrate before you switch, while still on Operaton: Operaton reads the camunda namespace as an
alternative (`new Namespace(OPERATON_BPMN_EXTENSIONS_NS, CAMUNDA_BPMN_EXTENSIONS_NS)`, and
`alternativeNamespace(CAMUNDA_NS, OPERATON_NS)` in its BPMN, CMMN and DMN model APIs). Run the recipe, deploy the
migrated models to Operaton, migrate the running process instances to the new versions, then switch to CIB seven.
On H2, CIB seven completed an instance migrated this way. Decision and case definitions have to be redeployed as
well; process instance migration covers BPMN process instances only.

### Admin group

Operaton has `Groups.OPERATON_ADMIN = "operaton-admin"`, CIB seven `Groups.CAMUNDA_ADMIN = "camunda-admin"`. Both
engines always add their own group to the admin groups, and the default `generalResourceWhitelistPattern` differs
accordingly (`[a-zA-Z0-9]+|operaton-admin` vs. `[a-zA-Z0-9]+|camunda-admin`). The recipe changes the constant in
code, not the data: migrate the group `operaton-admin`, its memberships and its authorizations to
`camunda-admin`, or configure `adminGroups` (and `generalResourceWhitelistPattern`) to keep `operaton-admin`.

### Webapps, webapp-neo and the Webclient

CIB seven 3.0.0 no longer contains the Webapps (Cockpit, Tasklist, Admin); the Webclient replaces them.
`cibseven-bpm-spring-boot-starter-webapp(-core)` is the Webclient. The recipe maps Operaton's webapp-neo
starters to it, and, by the naming rule, Operaton's Webapps starter as well. Plugins for the Webapps or for
webapp-neo, and their `META-INF/services` files, have no counterpart. The Operaton webapp properties `auth`,
`csrf`, `header-security`, `neo`, `security-config-file` and `session-cookie` do not exist in CIB seven.

### Operaton-only APIs

[tools/mapping-report.md](tools/mapping-report.md) is generated together with the recipe and lists what has no
counterpart in CIB seven 3.0.0:

- 12 Operaton modules (JBoss distribution, webapp-neo, the Webapps assemblies and distribution wars), plus the
  internal build modules `docs` and `license-book`,
- 100 public types, mostly the Webapps and webapp-neo plugin APIs, the health API
  (`org.operaton.bpm.engine.health`, `OperatonBpmHealthServiceConfiguration`), the model factory SPIs
  (`BpmnFactory`, `CmmnFactory`, `DmnFactory` and their parser factories) and Spring Boot webapp filters,
- 68 methods of types that exist in both, compared by name and number of parameters, among them
  `jobExecutorAcquireWithSkipLocked`, the webapp properties and changed parameter lists of Spring Boot
  configuration beans,
- 8 Operaton-named types, 4 Operaton-named methods and 2 `OPERATON_*` constants, and 16 service loader files
  whose interface does not exist in CIB seven or is test-only.

### Maven Central

`org.cibseven.bpm:cibseven-bom:3.0.0` resolves from Maven Central. 22 of the 92 CIB seven artifacts the recipe
maps to are not on Maven Central: Run, the Tomcat and WildFly distributions, `cibseven-sql-scripts`,
`cibseven-ejb-service`, `cibseven-jobexecutor-ra(r)`, `cibseven-bpm-archunit` and
`cibseven-test-utils-testcontainers`. Except for the last two, their Operaton counterparts are not on Maven
Central either.

### Known limitations

- If a class statically imports a `CAMUNDA_*` constant and also uses a different class's `OPERATON_*` constant
  of the same name, `ReplaceConstantWithAnotherConstant` writes the second one fully qualified with its
  `org.operaton` owner, which the package change does not rewrite. The build fails at that line; replace
  `org.operaton` by `org.cibseven` there.
- Strings and comments in Java code are not changed (for example a literal `"operaton-admin"`).

## Clean up

After the migration you can delete the file and rewrite plugin section from your pom.xml
