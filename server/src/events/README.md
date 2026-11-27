# Server events

`GET /events` is an SSE stream protected by `Authorization: Bearer <JWT>`.
Connections close when the JWT expires. A connected event is sent immediately,
followed by a heartbeat every 15 seconds. Disconnecting releases the subscription.

Inject `EventsService` into any server provider (the module is registered globally):

```ts
this.events.publishToUser(userId, 'document.updated', { documentId });
this.events.broadcast('announcement', { message: 'Maintenance soon' });
```

Private events must use `publishToUser`. Broadcast data is visible to every
authenticated user. Application events contain JSON `{ type, data }` in the SSE
data field; `data` should be a JSON-serializable object. There is no public publish
endpoint.

The frontend connects from AppRoot and exposes `onServerEvent(listener)` in
`src/services/server-events.ts`. It returns an unsubscribe function; components
should call that on unmount. `eventConnectionStatus` exposes the transport status.

Delivery is live and process-local: there is no replay or persistent queue.
Consumers should reload authoritative REST resources after reconnecting if they
need to recover missed changes. Multiple backend instances require a shared broker.
