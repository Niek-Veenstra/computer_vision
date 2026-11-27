import { EventsService } from './events.service';

describe('EventsService', () => {
  afterEach(() => jest.useRealTimers());

  it('isolates private events, broadcasts, and supports multiple connections', () => {
    const service = new EventsService();
    const alice = jest.fn();
    const aliceTab = jest.fn();
    const bob = jest.fn();
    const subscriptions = [
      service.subscribe('alice').subscribe(alice),
      service.subscribe('alice').subscribe(aliceTab),
      service.subscribe('bob').subscribe(bob),
    ];
    service.publishToUser('alice', 'document.updated', { id: '123' });
    expect(alice).toHaveBeenLastCalledWith({
      data: { type: 'document.updated', data: { id: '123' } },
    });
    expect(aliceTab).toHaveBeenCalledTimes(2);
    expect(bob).toHaveBeenCalledTimes(1);
    service.broadcast('announcement', { message: 'Hello' });
    expect(bob).toHaveBeenLastCalledWith({
      data: { type: 'announcement', data: { message: 'Hello' } },
    });
    subscriptions.forEach((subscription) => subscription.unsubscribe());
    service.broadcast('after.disconnect', {});
    expect(bob).toHaveBeenCalledTimes(2);
  });

  it('sends heartbeats and closes when the authenticated token expires', () => {
    jest.useFakeTimers();
    const service = new EventsService();
    const next = jest.fn();
    const complete = jest.fn();
    service
      .subscribe('alice', (Date.now() + 20000) / 1000)
      .subscribe({ next, complete });
    jest.advanceTimersByTime(15000);
    expect(next).toHaveBeenLastCalledWith({ type: 'heartbeat', data: {} });
    jest.advanceTimersByTime(5000);
    expect(complete).toHaveBeenCalledTimes(1);
    service.publishToUser('alice', 'private', {});
    expect(next).toHaveBeenCalledTimes(2);
    expect(jest.getTimerCount()).toBe(0);
  });
});
