import { Injectable } from '@nestjs/common';
import { filter, Subject } from 'rxjs';

@Injectable()
export class DocumentChanges {
  private readonly changes = new Subject<string>();

  forDocument(id: string) {
    return this.changes.pipe(filter((changedId) => changedId === id));
  }

  publish(id: string): void {
    this.changes.next(id);
  }
}
