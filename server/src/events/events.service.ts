import { Injectable, type MessageEvent } from '@nestjs/common';
import {
  Observable,
  Subject,
  filter,
  interval,
  map,
  merge,
  of,
  takeUntil,
  timer,
} from 'rxjs';

export type EventData = { [key: string]: unknown };

interface Delivery {
  userId: string | null;
  event: MessageEvent;
}

@Injectable()
export class EventsService {
  private readonly deliveries = new Subject<Delivery>();

  /** Send private data only to the intended user, including all their open tabs. */
  publishToUser(userId: string, type: string, data: EventData): void {
    this.deliveries.next({ userId, event: { data: { type, data } } });
  }

  /** Use only for data that every authenticated user is allowed to see. */
  broadcast(type: string, data: EventData): void {
    this.deliveries.next({ userId: null, event: { data: { type, data } } });
  }

  subscribe(userId: string, expiresAt?: number): Observable<MessageEvent> {
    const stream = merge(
      of({ type: 'connected', data: {} }),
      this.deliveries.pipe(
        filter(
          (delivery) => delivery.userId === null || delivery.userId === userId,
        ),
        map((delivery) => delivery.event),
      ),
      interval(15000).pipe(map(() => ({ type: 'heartbeat', data: {} }))),
    );

    if (expiresAt !== undefined) {
      return stream.pipe(
        takeUntil(timer(Math.max(0, expiresAt * 1000 - Date.now()))),
      );
    }
    return stream;
  }
}
