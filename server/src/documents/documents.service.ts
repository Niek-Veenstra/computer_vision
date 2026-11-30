import {
  BadRequestException,
  ConflictException,
  Injectable,
  type MessageEvent,
  NotFoundException,
  UnauthorizedException,
} from '@nestjs/common';
import { InjectRepository } from '@nestjs/typeorm';
import { concatMap, interval, map, merge, startWith, takeWhile } from 'rxjs';
import { DataSource, Repository } from 'typeorm';
import { User } from '../users/users.entity';
import { CreateDocumentDto } from './dto/create-document.dto';
import { UpdateDocumentDto } from './dto/update-document.dto';
import { DocumentMarkersService } from './markers/document-markers.service';
import { Document } from './documents.entity';
import { DocumentChanges } from './document-changes';

@Injectable()
export class DocumentsService {
  constructor(
    @InjectRepository(Document)
    private readonly documents: Repository<Document>,
    @InjectRepository(User)
    private readonly users: Repository<User>,
    private readonly dataSource: DataSource,
    private readonly documentMarkers: DocumentMarkersService,
    private readonly changes: DocumentChanges,
  ) {}

  findAll(userId: string): Promise<Document[]> {
    return this.documents.find({
      where: { ownerId: userId },
      order: { updatedAt: 'DESC' },
    });
  }

  async findOne(id: string, userId: string): Promise<Document> {
    const document = await this.documents.findOneBy({ id, ownerId: userId });
    if (!document) throw new NotFoundException('Document not found');
    return document;
  }

  async events(id: string, userId: string) {
    await this.findOne(id, userId);

    let version = 0;
    return merge(this.changes.forDocument(id), interval(15_000)).pipe(
      startWith(null),
      concatMap(() => this.documents.findOneBy({ id, ownerId: userId })),
      takeWhile((document): document is Document => document !== null),
      map((document): MessageEvent => {
        if (document.version <= version) {
          return { type: 'heartbeat', data: {} };
        }
        version = document.version;
        return { type: 'document', data: document };
      }),
    );
  }

  async create(dto: CreateDocumentDto, userId: string): Promise<Document> {
    await this.assertUserExists(userId);
    return this.dataSource.transaction(async (manager) => {
      const documents = manager.getRepository(Document);
      const document = await documents.save(
        documents.create({
          title: dto.title,
          content: dto.content,
          ownerId: userId,
          updatedById: userId,
        }),
      );
      await this.documentMarkers.synchronize(manager, document);
      return document;
    });
  }

  async update(
    id: string,
    dto: UpdateDocumentDto,
    userId: string,
  ): Promise<Document> {
    if (dto.title === undefined && dto.content === undefined) {
      throw new BadRequestException('Provide title or content to update');
    }
    await this.assertUserExists(userId);

    const updated = await this.dataSource.transaction(async (manager) => {
      const documents = manager.getRepository(Document);
      const result = await documents.update(
        { id, ownerId: userId, version: dto.version },
        {
          ...(dto.title !== undefined && { title: dto.title }),
          ...(dto.content !== undefined && { content: dto.content }),
          version: () => 'version + 1',
          updatedById: userId,
        },
      );
      if (!result.affected) {
        const current = await documents.findOneBy({ id, ownerId: userId });
        if (!current) throw new NotFoundException('Document not found');
        throw new ConflictException('Document version is outdated');
      }

      const document = await documents.findOneBy({ id, ownerId: userId });
      if (!document) throw new NotFoundException('Document not found');
      if (dto.content !== undefined) {
        await this.documentMarkers.synchronize(manager, document);
      }
      return document;
    });
    this.changes.publish(id);
    return updated;
  }

  async remove(id: string, userId: string): Promise<void> {
    const result = await this.documents.delete({ id, ownerId: userId });
    if (!result.affected) throw new NotFoundException('Document not found');
    this.changes.publish(id);
  }

  private async assertUserExists(userId: string): Promise<void> {
    if (!(await this.users.existsBy({ id: userId }))) {
      throw new UnauthorizedException('User not found');
    }
  }
}
