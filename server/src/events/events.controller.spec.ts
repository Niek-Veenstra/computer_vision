import { type INestApplication } from '@nestjs/common';
import { Test } from '@nestjs/testing';
import { JwtModule, JwtService } from '@nestjs/jwt';
import { UserJwtGuard } from '../auth/user-jwt.guard';
import { EventsController } from './events.controller';
import { EventsService } from './events.service';

describe('Authenticated event stream', () => {
  let app: INestApplication;
  let url: string;
  let jwt: JwtService;
  const userId = '550e8400-e29b-41d4-a716-446655440000';

  beforeAll(async () => {
    const module = await Test.createTestingModule({
      imports: [JwtModule.register({ secret: 'events-test-secret' })],
      controllers: [EventsController],
      providers: [EventsService, UserJwtGuard],
    }).compile();
    app = module.createNestApplication();
    await app.listen(0, '127.0.0.1');
    url = `${await app.getUrl()}/events`;
    jwt = module.get(JwtService);
  });

  afterAll(async () => {
    await app.close();
  });

  it('rejects missing, invalid and expired tokens before opening a stream', async () => {
    for (const token of [
      '',
      'invalid',
      jwt.sign({ sub: userId }, { expiresIn: -1 }),
    ]) {
      const response = await fetch(url, {
        headers: { Authorization: `Bearer ${token}` },
      });
      expect(response.status).toBe(401);
      expect(response.headers.get('content-type')).toContain(
        'application/json',
      );
      await response.text();
    }
  });

  it('opens an authenticated stream and delivers published JSON events', async () => {
    const controller = new AbortController();
    const response = await fetch(url, {
      headers: {
        Authorization: `Bearer ${jwt.sign({ sub: userId }, { expiresIn: 60 })}`,
      },
      signal: controller.signal,
    });
    expect(response.status).toBe(200);
    expect(response.headers.get('content-type')).toContain('text/event-stream');
    const reader = response.body!.getReader();
    try {
      await reader.read();
      app
        .get(EventsService)
        .publishToUser(userId, 'example.updated', { id: '123' });
      let received = '';
      while (!received.includes('example.updated')) {
        const chunk = await reader.read();
        if (chunk.done) throw new Error('Stream closed before event');
        received += new TextDecoder().decode(chunk.value);
      }
      expect(received).toContain('"data":{"id":"123"}');
    } finally {
      await reader.cancel();
      controller.abort();
    }
  });
});
