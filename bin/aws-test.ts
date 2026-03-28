#!/usr/bin/env node
import 'source-map-support/register';
import * as cdk from 'aws-cdk-lib';
import { AwsTestStack } from '../lib/aws-test-stack';

const app = new cdk.App();
new AwsTestStack(app, 'AwsTestStack', {
  env: {
    account: process.env.CDK_DEFAULT_ACCOUNT,
    region: process.env.CDK_DEFAULT_REGION,
  },
  description: 'YouTube video ingestion, clipping, and S3 storage pipeline',
});
