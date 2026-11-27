import { ExecutionContext, Injectable } from '@nestjs/common';
import { JwtService } from '@nestjs/jwt';
import type { Request } from 'express';
import { UserJwtGuard } from './user-jwt.guard';

@Injectable()
export class OptionalUserJwtGuard extends UserJwtGuard {
  constructor(jwtService: JwtService) {
    super(jwtService);
  }

  canActivate(context: ExecutionContext): Promise<boolean> {
    const request = context.switchToHttp().getRequest<Request>();
    if (request.headers.authorization === undefined)
      return Promise.resolve(true);
    return super.canActivate(context);
  }
}
