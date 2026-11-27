import { NotFoundException } from '@nestjs/common';
import { firstValueFrom, of, toArray } from 'rxjs';
import { DocumentChanges } from './document-changes';
import { DocumentEventsController } from './documents.controller';

describe('DocumentEventsController', () => {
  const documents = { events: jest.fn() };
  const markers = { findAll: jest.fn() };
  const sessions = { findActiveForScanner: jest.fn(), isActive: jest.fn() };
  const scanners = { isKeyActive: jest.fn() };
  const changes = new DocumentChanges();
  const controller = new DocumentEventsController(
    documents as never,
    markers as never,
    sessions as never,
    scanners as never,
    changes,
  );
  const scannerRequest = {
    scanner: { id: 'scanner' },
    header: () => 'key',
  } as never;

  beforeEach(() => {
    jest.resetAllMocks();
    sessions.findActiveForScanner.mockResolvedValue({
      id: 'session',
      documentId: 'doc',
    });
    sessions.isActive.mockResolvedValue(true);
    scanners.isKeyActive.mockResolvedValue(true);
    markers.findAll.mockResolvedValue({ version: 4 });
  });

  it('delivers the existing document stream to the browser', async () => {
    const event = { type: 'document', data: { id: 'doc' } };
    documents.events.mockResolvedValue(of(event));
    const stream = await controller.events('doc', { userId: 'owner' } as never);
    expect(await firstValueFrom(stream)).toEqual(event);
    expect(documents.events).toHaveBeenCalledWith('doc', 'owner');
    expect(markers.findAll).not.toHaveBeenCalled();
  });

  it('only delivers a marker invalidation to the scanner', async () => {
    const stream = await controller.events('doc', scannerRequest);
    expect(await firstValueFrom(stream)).toEqual({
      type: 'markers-changed',
      data: { documentId: 'doc', version: 4 },
    });
    expect(documents.events).not.toHaveBeenCalled();
    expect(sessions.isActive).toHaveBeenCalledWith('session', 'doc', 'scanner');
  });

  it('rejects subscriptions outside the scanner assignment', async () => {
    await expect(controller.events('other', scannerRequest)).rejects.toThrow(
      NotFoundException,
    );
  });

  it.each(['key', 'session'])(
    'closes the stream when the %s is invalid',
    async (invalid) => {
      if (invalid === 'key') scanners.isKeyActive.mockResolvedValue(false);
      else sessions.isActive.mockResolvedValue(false);
      const stream = await controller.events('doc', scannerRequest);
      expect(await firstValueFrom(stream.pipe(toArray()))).toEqual([]);
      expect(markers.findAll).not.toHaveBeenCalled();
    },
  );
});
