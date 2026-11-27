import { ApiBearerAuth } from '@nestjs/swagger';
import { Controller, Req, Sse, UseGuards } from '@nestjs/common';
import {
  UserJwtGuard,
  type AuthenticatedRequest,
} from '../auth/user-jwt.guard';
import { EventsService } from './events.service';

@Controller('events')
@ApiBearerAuth()
@UseGuards(UserJwtGuard)
export class EventsController {
  constructor(private readonly events: EventsService) {}

  @Sse()
  subscribe(@Req() request: AuthenticatedRequest) {
    return this.events.subscribe(request.userId, request.tokenExpiresAt);
  }
}
