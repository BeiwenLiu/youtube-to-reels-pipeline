import * as cdk from 'aws-cdk-lib';
import { Construct } from 'constructs';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as lambda from 'aws-cdk-lib/aws-lambda';
import * as apigateway from 'aws-cdk-lib/aws-apigateway';
import * as s3n from 'aws-cdk-lib/aws-s3-notifications';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as logs from 'aws-cdk-lib/aws-logs';

export class AwsTestStack extends cdk.Stack {
  constructor(scope: Construct, id: string, props?: cdk.StackProps) {
    super(scope, id, props);

    // ─── S3 Buckets ──────────────────────────────────────────────────────────

    const rawBucket = new s3.Bucket(this, 'RawVideoBucket', {
      // Auto-generate name to avoid global conflicts
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
      // Automatically purge raw downloads after 2 days to stay free-tier friendly
      lifecycleRules: [
        {
          id: 'expire-raw-videos',
          expiration: cdk.Duration.days(2),
          prefix: 'raw/',
        },
      ],
      cors: [
        {
          allowedMethods: [s3.HttpMethods.GET],
          allowedOrigins: ['*'],
          allowedHeaders: ['*'],
        },
      ],
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
    });

    const outputBucket = new s3.Bucket(this, 'ProcessedClipsBucket', {
      removalPolicy: cdk.RemovalPolicy.DESTROY,
      autoDeleteObjects: true,
      cors: [
        {
          allowedMethods: [s3.HttpMethods.GET],
          allowedOrigins: ['*'],
          allowedHeaders: ['*'],
        },
      ],
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
    });

    // ─── Lambda Layers ────────────────────────────────────────────────────────

    // yt-dlp layer: binary lives at layers/yt-dlp/bin/yt-dlp
    // Run `npm run layers:build` to populate before deploying.
    const ytDlpLayer = new lambda.LayerVersion(this, 'YtDlpLayer', {
      code: lambda.Code.fromAsset('layers/yt-dlp'),
      compatibleRuntimes: [lambda.Runtime.PYTHON_3_11],
      compatibleArchitectures: [lambda.Architecture.X86_64],
      description: 'yt-dlp binary (AMD64)',
    });

    // FFmpeg + FFprobe layer: binaries at layers/ffmpeg/bin/ffmpeg & ffprobe
    const ffmpegLayer = new lambda.LayerVersion(this, 'FfmpegLayer', {
      code: lambda.Code.fromAsset('layers/ffmpeg'),
      compatibleRuntimes: [lambda.Runtime.PYTHON_3_11],
      compatibleArchitectures: [lambda.Architecture.X86_64],
      description: 'FFmpeg + FFprobe static binaries (AMD64)',
    });

    // ─── CloudWatch Log Groups (explicit, so they get a retention policy) ────

    const downloaderLogGroup = new logs.LogGroup(this, 'DownloaderLogGroup', {
      logGroupName: '/aws/lambda/yt-downloader',
      retention: logs.RetentionDays.ONE_WEEK,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    const clipperLogGroup = new logs.LogGroup(this, 'ClipperLogGroup', {
      logGroupName: '/aws/lambda/yt-clipper',
      retention: logs.RetentionDays.ONE_WEEK,
      removalPolicy: cdk.RemovalPolicy.DESTROY,
    });

    // ─── Downloader Lambda ───────────────────────────────────────────────────
    //
    // Triggered by POST /ingest.
    // Downloads the YouTube video to /tmp then uploads the mp4 to rawBucket.
    // Ephemeral storage is set to 5 GB; videos > ~4 GB will fail (Lambda limit).

    const downloaderFn = new lambda.Function(this, 'DownloaderFunction', {
      functionName: 'yt-downloader',
      runtime: lambda.Runtime.PYTHON_3_11,
      architecture: lambda.Architecture.X86_64,
      handler: 'handler.handler',
      code: lambda.Code.fromAsset('lambda/downloader'),
      timeout: cdk.Duration.minutes(15),
      memorySize: 1024, // 1 GB — keeps download + yt-dlp overhead comfortable
      ephemeralStorageSize: cdk.Size.gibibytes(5), // /tmp up to 5 GB
      layers: [ytDlpLayer],
      environment: {
        RAW_BUCKET: rawBucket.bucketName,
        POWERTOOLS_SERVICE_NAME: 'yt-downloader',
      },
      logGroup: downloaderLogGroup,
    });

    rawBucket.grantWrite(downloaderFn);

    // ─── Clipper Lambda ───────────────────────────────────────────────────────
    //
    // Triggered by S3 PUT on the raw bucket (prefix: raw/).
    // Downloads the raw mp4, splits it into 30-60 s chunks, crops each to
    // 9:16 vertical (1080×1920), and uploads clips to outputBucket.
    //
    // 3008 MB is the highest memory tier before cost jumps — FFmpeg benefits
    // from both the extra RAM and the proportionally faster vCPU allocation.

    const clipperFn = new lambda.Function(this, 'ClipperFunction', {
      functionName: 'yt-clipper',
      runtime: lambda.Runtime.PYTHON_3_11,
      architecture: lambda.Architecture.X86_64,
      handler: 'handler.handler',
      code: lambda.Code.fromAsset('lambda/clipper'),
      timeout: cdk.Duration.minutes(15),
      memorySize: 3008,
      ephemeralStorageSize: cdk.Size.gibibytes(5),
      layers: [ffmpegLayer],
      environment: {
        OUTPUT_BUCKET: outputBucket.bucketName,
        CLIP_DURATION: '45', // target seconds per clip (30-60 range)
        POWERTOOLS_SERVICE_NAME: 'yt-clipper',
      },
      // Limit concurrency so a burst of S3 events doesn't spawn dozens of
      // 3 GB FFmpeg jobs simultaneously and blow the free-tier GB-seconds.
      reservedConcurrentExecutions: 2,
      logGroup: clipperLogGroup,
    });

    rawBucket.grantRead(clipperFn);
    outputBucket.grantWrite(clipperFn);

    // S3 → clipper notification (only mp4 objects under raw/)
    rawBucket.addEventNotification(
      s3.EventType.OBJECT_CREATED,
      new s3n.LambdaDestination(clipperFn),
      { prefix: 'raw/', suffix: '.mp4' },
    );

    // ─── API Gateway ─────────────────────────────────────────────────────────

    const api = new apigateway.RestApi(this, 'VideoIngestionApi', {
      restApiName: 'yt-ingestion-api',
      description: 'Accepts a YouTube URL and kicks off the download pipeline',
      deployOptions: {
        stageName: 'v1',
        throttlingRateLimit: 10,   // requests/sec
        throttlingBurstLimit: 20,
      },
      defaultCorsPreflightOptions: {
        allowOrigins: apigateway.Cors.ALL_ORIGINS,
        allowMethods: ['POST', 'OPTIONS'],
        allowHeaders: ['Content-Type'],
      },
    });

    const requestValidator = new apigateway.RequestValidator(
      this,
      'BodyValidator',
      {
        restApi: api,
        requestValidatorName: 'validate-body',
        validateRequestBody: true,
        validateRequestParameters: false,
      },
    );

    const ingestModel = api.addModel('IngestRequest', {
      contentType: 'application/json',
      modelName: 'IngestRequest',
      schema: {
        type: apigateway.JsonSchemaType.OBJECT,
        required: ['url'],
        properties: {
          url: { type: apigateway.JsonSchemaType.STRING },
        },
      },
    });

    const ingest = api.root.addResource('ingest');
    ingest.addMethod(
      'POST',
      new apigateway.LambdaIntegration(downloaderFn, {
        timeout: cdk.Duration.seconds(29), // API GW hard max is 29 s
        // The Lambda itself runs async beyond that — client gets a 200
        // immediately when the response body is returned or a 504 if the
        // integration times out before the Lambda responds.
      }),
      {
        requestValidator,
        requestModels: { 'application/json': ingestModel },
      },
    );

    // ─── Outputs ─────────────────────────────────────────────────────────────

    new cdk.CfnOutput(this, 'ApiEndpoint', {
      value: `${api.url}ingest`,
      description: 'POST a JSON body {"url": "<youtube_url>"} to this endpoint',
    });

    new cdk.CfnOutput(this, 'RawBucketName', {
      value: rawBucket.bucketName,
      description: 'S3 bucket for raw downloaded videos',
    });

    new cdk.CfnOutput(this, 'OutputBucketName', {
      value: outputBucket.bucketName,
      description: 'S3 bucket for processed vertical clips',
    });

    new cdk.CfnOutput(this, 'DownloaderFunctionName', {
      value: downloaderFn.functionName,
    });

    new cdk.CfnOutput(this, 'ClipperFunctionName', {
      value: clipperFn.functionName,
    });
  }
}
