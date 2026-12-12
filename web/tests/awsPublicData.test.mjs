import assert from 'node:assert/strict'
import { test } from 'node:test'
import { parsePublicPrices } from '../src/features/home/awsPublicData.ts'

const publicationDate = '2026-11-27T00:00:00Z'
const seoul = { regionCode: 'ap-northeast-2', locationType: 'AWS Region' }
const alb = { ...seoul, operation: 'LoadBalancing:Application', usagetype: 'APN2-LoadBalancerUsage' }
const s3 = { ...seoul, operation: '', usagetype: 'APN2-TimedStorage-ByteHrs', volumeType: 'Standard', storageClass: 'General Purpose' }

const price = (unit, usd, endRange = 'Inf', beginRange = '0') => ({ unit, beginRange, endRange, pricePerUnit: { USD: usd } })

test('reads only public Seoul application load balancer prices', () => {
  const catalog = {
    offerCode: 'AWSELB', publicationDate,
    products: {
      application: { sku: 'application', attributes: alb },
      network: { sku: 'network', attributes: { ...alb, operation: 'LoadBalancing:Network' } },
      outposts: { sku: 'outposts', attributes: { ...alb, locationType: 'AWS Outposts' } },
      tokyo: { sku: 'tokyo', attributes: { ...alb, regionCode: 'ap-northeast-1' } },
      capacity: { sku: 'capacity', attributes: { ...alb, usagetype: 'APN2-LCUUsage' } },
    },
    terms: { OnDemand: {
      application: { offer: { priceDimensions: { one: price('Hrs', '0.0225000000') } } },
      capacity: { offer: { priceDimensions: { one: price('LCU-Hrs', '0.0080000000') } } },
    } },
  }
  assert.deepEqual(parsePublicPrices(catalog, 'AWSELB'), { publishedAt: publicationDate, rates: { alb: .0225, lcu: .008 } })
  assert.throws(() => parsePublicPrices(catalog, 'AmazonS3'), /Invalid AWS price file/)
})

test('uses the first S3 Standard storage tier and never substitutes a missing price', () => {
  const catalog = {
    offerCode: 'AmazonS3', publicationDate, products: { storage: { sku: 'storage', attributes: s3 } },
    terms: { OnDemand: { storage: { offer: { priceDimensions: {
      next: price('GB-Mo', '0.024', '512000', '51200'),
      first: price('GB-Mo', '0.025', '51200'),
    } } } } },
  }
  assert.deepEqual(parsePublicPrices(catalog, 'AmazonS3'), { publishedAt: publicationDate, rates: { s3: .025 } })
  delete catalog.terms.OnDemand.storage.offer.priceDimensions.first
  assert.deepEqual(parsePublicPrices(catalog, 'AmazonS3'), { publishedAt: publicationDate, rates: {} })
})

test('reads the Seoul hourly in-use public IPv4 address price', () => {
  const ipv4 = { ...seoul, operation: '', usagetype: 'APN2-PublicIPv4:InUseAddress' }
  const catalog = {
    offerCode: 'AmazonVPC', publicationDate,
    products: {
      inUse: { sku: 'inUse', attributes: ipv4 },
      idle: { sku: 'idle', attributes: { ...ipv4, usagetype: 'APN2-PublicIPv4:IdleAddress' } },
    },
    terms: { OnDemand: { inUse: { offer: { priceDimensions: { one: price('Hrs', '0.005') } } } } },
  }
  assert.deepEqual(parsePublicPrices(catalog, 'AmazonVPC'), { publishedAt: publicationDate, rates: { ipv4: .005 } })
})
