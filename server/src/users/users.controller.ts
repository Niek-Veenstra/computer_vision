import { ApiBearerAuth, ApiOperation } from '@nestjs/swagger';
import {
  Body,
  Controller,
  ForbiddenException,
  Get,
  Param,
  ParseUUIDPipe,
  Patch,
  Post,
  Req,
  UseGuards,
} from '@nestjs/common';
import { UsersService } from './users.service';
import type { PublicUser, UserProfile } from './users.service';
import { CreateUserDto } from './dto/create-user.dto';
import { UpdateUserDto } from './dto/update-user.dto';
import { UserJwtGuard } from '../auth/user-jwt.guard';
import { OptionalUserJwtGuard } from '../auth/optional-user-jwt.guard';
import type { AuthenticatedRequest } from '../auth/user-jwt.guard';

@Controller('users')
export class UsersController {
  constructor(private readonly usersService: UsersService) {}

  @Get()
  async findAll(): Promise<PublicUser[]> {
    return this.usersService.findAllPublic();
  }

  @Get(':id')
  @ApiOperation({ security: [{}, { bearer: [] }] })
  @UseGuards(OptionalUserJwtGuard)
  findOneById(
    @Param('id', ParseUUIDPipe) id: string,
    @Req() request: AuthenticatedRequest,
  ): Promise<PublicUser | UserProfile> {
    if (id === request.userId) return this.usersService.findProfile(id);
    return this.usersService.findPublicProfile(id);
  }

  @Patch(':id')
  @ApiBearerAuth()
  @UseGuards(UserJwtGuard)
  update(
    @Param('id', ParseUUIDPipe) id: string,
    @Req() request: AuthenticatedRequest,
    @Body() dto: UpdateUserDto,
  ): Promise<UserProfile> {
    if (id !== request.userId) {
      throw new ForbiddenException('You can only update your own account.');
    }
    return this.usersService.update(id, dto);
  }

  @Post()
  async create(@Body() dto: CreateUserDto): Promise<PublicUser> {
    const user = await this.usersService.create(dto);
    return this.usersService.findPublicProfile(user.id);
  }
}
