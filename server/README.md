<p align="center">
  <a href="http://nestjs.com/" target="blank"><img src="https://nestjs.com/img/logo-small.svg" width="120" alt="Nest Logo" /></a>
</p>

[circleci-image]: https://img.shields.io/circleci/build/github/nestjs/nest/master?token=abc123def456
[circleci-url]: https://circleci.com/gh/nestjs/nest

  <p align="center">A progressive <a href="http://nodejs.org" target="_blank">Node.js</a> framework for building efficient and scalable server-side applications.</p>
    <p align="center">
<a href="https://www.npmjs.com/~nestjscore" target="_blank"><img src="https://img.shields.io/npm/v/@nestjs/core.svg" alt="NPM Version" /></a>
<a href="https://www.npmjs.com/~nestjscore" target="_blank"><img src="https://img.shields.io/npm/l/@nestjs/core.svg" alt="Package License" /></a>
<a href="https://www.npmjs.com/~nestjscore" target="_blank"><img src="https://img.shields.io/npm/dm/@nestjs/common.svg" alt="NPM Downloads" /></a>
<a href="https://circleci.com/gh/nestjs/nest" target="_blank"><img src="https://img.shields.io/circleci/build/github/nestjs/nest/master" alt="CircleCI" /></a>
<a href="https://discord.gg/G7Qnnhy" target="_blank"><img src="https://img.shields.io/badge/discord-online-brightgreen.svg" alt="Discord"/></a>
<a href="https://opencollective.com/nest#backer" target="_blank"><img src="https://opencollective.com/nest/backers/badge.svg" alt="Backers on Open Collective" /></a>
<a href="https://opencollective.com/nest#sponsor" target="_blank"><img src="https://opencollective.com/nest/sponsors/badge.svg" alt="Sponsors on Open Collective" /></a>
  <a href="https://paypal.me/kamilmysliwiec" target="_blank"><img src="https://img.shields.io/badge/Donate-PayPal-ff3f59.svg" alt="Donate us"/></a>
    <a href="https://opencollective.com/nest#sponsor"  target="_blank"><img src="https://img.shields.io/badge/Support%20us-Open%20Collective-41B883.svg" alt="Support us"></a>
  <a href="https://twitter.com/nestframework" target="_blank"><img src="https://img.shields.io/twitter/follow/nestframework.svg?style=social&label=Follow" alt="Follow us on Twitter"></a>
</p>
  <!--[![Backers on Open Collective](https://opencollective.com/nest/backers/badge.svg)](https://opencollective.com/nest#backer)
  [![Sponsors on Open Collective](https://opencollective.com/nest/sponsors/badge.svg)](https://opencollective.com/nest#sponsor)-->

## Description

[Nest](https://github.com/nestjs/nest) framework TypeScript starter repository.

## Project setup

```bash
$ npm install
```

Copy `.env.example` to `.env` and set the database connection values and
`JWT_SECRET`. The database settings are required by both the NestJS application
and the TypeORM data source. `DB_TYPE` currently supports `postgres`.
Docker Compose reads the database port, username, password, and database name
from the same `.env` file. Start the local database with `docker compose up -d`.
PostgreSQL only applies these credentials when initializing an empty data volume.
Changing `.env` later also requires updating the credentials in the existing
database; recreating the container alone does not update them.

## Documents API

Run `npm run db:migrate` against an empty PostgreSQL database. This creates the
`user` table first, then the `documents` table with a foreign key from
`updated_by` to `user.id`. Migrations live in `src/database/migrations`; the
command reads connection settings from `.env`.
The documents endpoints require `Authorization: Bearer <token>` from
`POST /auth/authenticate`.

| Method   | Route            | Purpose                                                        |
| -------- | ---------------- | -------------------------------------------------------------- |
| `GET`    | `/documents`     | List documents                                                 |
| `GET`    | `/documents/:id` | Get one document                                               |
| `POST`   | `/documents`     | Create with `title` and Tiptap `content`                       |
| `PATCH`  | `/documents/:id` | Update `title` and/or `content`; include the current `version` |
| `DELETE` | `/documents/:id` | Delete a document                                              |

Documents start at version 1. Each successful `PATCH` increments the version and
sets `updated_by` to the authenticated user. If the supplied version is stale,
the API returns `409 Conflict`.

### Reader marker API

An editor can create or remove inline Tiptap `recognitionMarker` nodes through
the regular document API. A marker has a UUID, label and its own inline
content. Any registered reader authenticates with `X-Scanner-Key`; it may read marker
data and update marker content, but cannot create or delete markers.

| Method  | Route                              | Purpose                                             |
| ------- | ---------------------------------- | --------------------------------------------------- |
| `GET`   | `/documents/:id/markers`           | Return the document version and marker subresources |
| `PATCH` | `/documents/:id/markers/:markerId` | Replace the content inside one existing marker      |

Example body for setting marker content:

```json
{
  "operationId": "1480d919-14eb-49d4-8f40-50cf5bd815c9",
  "version": 3,
  "content": [{ "type": "inlineMath", "value": "8-4=4" }]
}
```

Send an empty `content` array to clear a marker while keeping the marker itself.
The server locks the document row, checks its version, updates the nested
content and increments the document version. Repeating the latest operation is
idempotent. A stale version, reused operation ID with different input, or
duplicate marker ID returns `409 Conflict`.

There is intentionally no reader `POST` or `DELETE` route for markers. Marker
existence is synchronized only when the normal document controller saves
document content.

## Compile and run the project

```bash
# development
$ npm run start

# watch mode
$ npm run start:dev

# production mode
$ npm run start:prod
```

## Run tests

```bash
# unit tests
$ npm run test

# e2e tests
$ npm run test:e2e

# test coverage
$ npm run test:cov
```

The end-to-end tests require Docker. Each suite starts an isolated PostgreSQL
16 container, runs the production migrations and removes the container
afterwards. The suites cover authentication, users, documents, scanners and
document markers through their HTTP APIs.
GitHub Actions runs this suite for every push and pull request. Configure the
`Backend integration tests` check as required in a branch ruleset to block
merges when it fails.

## Deployment

When you're ready to deploy your NestJS application to production, there are some key steps you can take to ensure it runs as efficiently as possible. Check out the [deployment documentation](https://docs.nestjs.com/deployment) for more information.

If you are looking for a cloud-based platform to deploy your NestJS application, check out [Mau](https://mau.nestjs.com), our official platform for deploying NestJS applications on AWS. Mau makes deployment straightforward and fast, requiring just a few simple steps:

```bash
$ npm install -g @nestjs/mau
$ mau deploy
```

With Mau, you can deploy your application in just a few clicks, allowing you to focus on building features rather than managing infrastructure.

## Resources

Check out a few resources that may come in handy when working with NestJS:

- Visit the [NestJS Documentation](https://docs.nestjs.com) to learn more about the framework.
- For questions and support, please visit our [Discord channel](https://discord.gg/G7Qnnhy).
- To dive deeper and get more hands-on experience, check out our official video [courses](https://courses.nestjs.com/).
- Deploy your application to AWS with the help of [NestJS Mau](https://mau.nestjs.com) in just a few clicks.
- Visualize your application graph and interact with the NestJS application in real-time using [NestJS Devtools](https://devtools.nestjs.com).
- Need help with your project (part-time to full-time)? Check out our official [enterprise support](https://enterprise.nestjs.com).
- To stay in the loop and get updates, follow us on [X](https://x.com/nestframework) and [LinkedIn](https://linkedin.com/company/nestjs).
- Looking for a job, or have a job to offer? Check out our official [Jobs board](https://jobs.nestjs.com).

## Support

Nest is an MIT-licensed open source project. It can grow thanks to the sponsors and support by the amazing backers. If you'd like to join them, please [read more here](https://docs.nestjs.com/support).

## Stay in touch

- Author - [Kamil Myśliwiec](https://twitter.com/kammysliwiec)
- Website - [https://nestjs.com](https://nestjs.com/)
- Twitter - [@nestframework](https://twitter.com/nestframework)

## License

Nest is [MIT licensed](https://github.com/nestjs/nest/blob/master/LICENSE).

## API documentation

Swagger UI is available at `/api/docs` while the server is running (by default,
http://localhost:3000/api/docs). The OpenAPI JSON is at `/api/docs-json`.
Use **Authorize** to supply a user Bearer token or an `X-Scanner-Key` API key.
Marker endpoints also require an active scan session for the document.
Request DTO schemas are generated by the Nest Swagger CLI plugin.

User profiles use `GET /users/{id}`. Public callers receive the public profile;
a valid Bearer token for that same user also includes the account logo.
Use authenticated `PATCH /users/{id}` to update your own account. Send only the
fields to change (`firstName`, `lastName`, `email`, `logoDataUrl`, `password`).
When changing `password`, also supply `currentPassword`. Both password fields
must be supplied together. Profile and password changes are saved together,
and the response is the updated profile without password fields (HTTP 200).
