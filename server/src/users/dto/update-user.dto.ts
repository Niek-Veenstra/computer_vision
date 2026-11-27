import { Transform } from 'class-transformer';
import {
  IsEmail,
  IsOptional,
  IsString,
  MaxLength,
  MinLength,
  ValidateIf,
} from 'class-validator';

export class UpdateUserDto {
  @Transform(({ value }: { value: unknown }) =>
    typeof value === 'string' ? value.trim() : value,
  )
  @ValidateIf((_, value: unknown) => value !== undefined)
  @IsString()
  @MinLength(1)
  @MaxLength(100)
  firstName?: string;

  @Transform(({ value }: { value: unknown }) =>
    typeof value === 'string' ? value.trim() : value,
  )
  @ValidateIf((_, value: unknown) => value !== undefined)
  @IsString()
  @MinLength(1)
  @MaxLength(100)
  lastName?: string;

  @Transform(({ value }: { value: unknown }) =>
    typeof value === 'string' ? value.trim().toLowerCase() : value,
  )
  @ValidateIf((_, value: unknown) => value !== undefined)
  @IsEmail()
  @MaxLength(254)
  email?: string;

  @IsOptional()
  @IsString()
  @MaxLength(1_400_000)
  logoDataUrl?: string | null;
  @ValidateIf(
    (dto: UpdateUserDto) =>
      dto.password !== undefined || dto.currentPassword !== undefined,
  )
  @IsString()
  @MinLength(8)
  @MaxLength(128)
  password?: string;

  @ValidateIf(
    (dto: UpdateUserDto) =>
      dto.password !== undefined || dto.currentPassword !== undefined,
  )
  @IsString()
  @MinLength(1)
  currentPassword?: string;
}
