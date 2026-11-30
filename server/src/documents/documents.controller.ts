import { ApiBearerAuth } from '@nestjs/swagger';
import {
  Body,
  Controller,
  Delete,
  Get,
  Header,
  HttpCode,
  HttpStatus,
  Param,
  ParseUUIDPipe,
  Patch,
  Post,
  Req,
  Sse,
  UseGuards,
  UnauthorizedException,
  ExecutionContext,
  Injectable,
  NotFoundException,
  type CanActivate,
} from '@nestjs/common';
import { CreateDocumentDto } from './dto/create-document.dto';
import { UpdateDocumentDto } from './dto/update-document.dto';
import { UserJwtGuard } from '../auth/user-jwt.guard';
import type { AuthenticatedRequest } from '../auth/user-jwt.guard';
import { Document } from './documents.entity';
import {
  ScannerApiKeyGuard,
  type ScannerRequest,
} from '../scanners/scanner-api-key.guard';
import { ScannersService } from '../scanners/scanners.service';
import { ScanSessionsService } from './scan-sessions/scan-sessions.service';
import { DocumentChanges } from './document-changes';
import { DocumentMarkersService } from './markers/document-markers.service';
import { interval, merge, startWith, concatMap, takeWhile, map } from 'rxjs';
import { DocumentsService } from './documents.service';

@Controller('documents')
@ApiBearerAuth()
@UseGuards(UserJwtGuard)
export class DocumentsController {
  constructor(private readonly documentsService: DocumentsService) {}

  @Get()
  findAll(@Req() request: AuthenticatedRequest): Promise<Document[]> {
    return this.documentsService.findAll(request.userId);
  }

  @Get(':id')
  findOne(
    @Param('id', ParseUUIDPipe) id: string,
    @Req() request: AuthenticatedRequest,
  ): Promise<Document> {
    return this.documentsService.findOne(id, request.userId);
  }

  @Post()
  create(
    @Body() dto: CreateDocumentDto,
    @Req() request: AuthenticatedRequest,
  ): Promise<Document> {
    return this.documentsService.create(dto, request.userId);
  }

  @Patch(':id')
  update(
    @Param('id', ParseUUIDPipe) id: string,
    @Body() dto: UpdateDocumentDto,
    @Req() request: AuthenticatedRequest,
  ): Promise<Document> {
    return this.documentsService.update(id, dto, request.userId);
  }

  @Delete(':id')
  @HttpCode(HttpStatus.NO_CONTENT)
  remove(
    @Param('id', ParseUUIDPipe) id: string,
    @Req() request: AuthenticatedRequest,
  ): Promise<void> {
    return this.documentsService.remove(id, request.userId);
  }
}

type EventRequest = AuthenticatedRequest & ScannerRequest;

@Injectable()
export class DocumentEventGuard implements CanActivate {
  constructor(
    private readonly users: UserJwtGuard,
    private readonly scanners: ScannerApiKeyGuard,
  ) {}

  canActivate(context: ExecutionContext) {
    const request = context.switchToHttp().getRequest<EventRequest>();
    const hasScanner = request.headers['x-scanner-key'] !== undefined;
    const hasUser = request.headers.authorization !== undefined;
    if (hasScanner === hasUser) throw new UnauthorizedException();
    if (hasScanner) return this.scanners.canActivate(context);
    return this.users.canActivate(context);
  }
}

@Controller('documents')
export class DocumentEventsController {
  constructor(
    private readonly documents: DocumentsService,
    private readonly markers: DocumentMarkersService,
    private readonly sessions: ScanSessionsService,
    private readonly scanners: ScannersService,
    private readonly changes: DocumentChanges,
  ) {}

  @Sse(':id/events')
  @Header('X-Accel-Buffering', 'no')
  @UseGuards(DocumentEventGuard)
  async events(
    @Param('id', ParseUUIDPipe) id: string,
    @Req() request: EventRequest,
  ) {
    if (!request.scanner) return this.documents.events(id, request.userId);

    const scannerId = request.scanner.id;
    const key = request.header('X-Scanner-Key')!;
    const session = await this.sessions.findActiveForScanner(scannerId);
    if (session.documentId !== id) {
      throw new NotFoundException('No active scan session for this document');
    }
    let version = -1;
    return merge(this.changes.forDocument(id), interval(15_000)).pipe(
      startWith(null),
      concatMap(async () => {
        if (!(await this.scanners.isKeyActive(scannerId, key))) return null;
        if (!(await this.sessions.isActive(session.id, id, scannerId)))
          return null;
        return this.markers.findAll(id);
      }),
      takeWhile((document) => document !== null),
      map((document) => {
        if (document.version <= version) return { type: 'heartbeat', data: {} };
        version = document.version;
        return { type: 'markers-changed', data: { documentId: id, version } };
      }),
    );
  }
}
